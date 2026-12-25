"""Emit clean OMML from the Formularly AST and validate OMML structure.

The emitter is pure standard library (:mod:`xml.etree.ElementTree`).  It
produces schema-shaped ``m:oMath`` / ``m:oMathPara`` elements that Word and
PowerPoint accept, and the validator checks element order, required slots,
namespaces and property values.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .astmodel import (
    classify_role, clone, normalize_math, normalize_node, to_plain_text,
)

M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML_NS = "http://www.w3.org/XML/1998/namespace"

ET.register_namespace("m", M)
ET.register_namespace("w", W)

BIG_OPS = set("∑∏∐∫∬∭⨌∮∯∰⋃⋂⋁⋀⨁⨂⨀⨄⨆")
ARROW_KIND_TO_CHAR = {
    "rightarrow": "→", "leftarrow": "←", "leftrightarrow": "↔",
    "Rightarrow": "⇒", "Leftarrow": "⇐", "Leftrightarrow": "⇔",
    "mapsto": "↦", "rightharpoonup": "⇀", "leftharpoonup": "↼",
    "equilibrium": "⇌", "longrightarrow": "⟶", "longleftarrow": "⟵",
    "longleftrightarrow": "⟷", "longequal": "=",
}
ACCENT_KIND_TO_CHAR = {
    "dot": "˙", "ddot": "¨", "dddot": "⃛", "hat": "^", "widehat": "^",
    "tilde": "~", "widetilde": "~", "bar": "¯", "vec": "→", "check": "ˇ",
    "breve": "˘", "ring": "˚", "overrightarrow": "→", "overleftarrow": "←",
    "overleftrightarrow": "↔", "not": "/", "acute": "ˊ", "grave": "ˋ",
}
FENCE_MAP = {
    "paren": ("(", ")"), "bracket": ("[", "]"), "brace": ("{", "}"),
    "braceLeft": ("{", ""), "braceRight": ("", "}"), "bar": ("|", "|"),
    "norm": ("‖", "‖"),
}


def m(tag: str) -> str:
    return f"{{{M}}}{tag}"


def w(tag: str) -> str:
    return f"{{{W}}}{tag}"


def _local(tag: Any) -> str:
    return tag.split("}", 1)[1] if isinstance(tag, str) and tag.startswith("{") else str(tag)


def _ns(tag: Any) -> str:
    if isinstance(tag, str) and tag.startswith("{"):
        return tag[1:].split("}", 1)[0]
    return ""


def _val_el(parent: ET.Element, tag: str, val: str) -> ET.Element:
    el = ET.SubElement(parent, m(tag))
    el.set(m("val"), str(val))
    return el


def _add_text(t: ET.Element, text: str) -> None:
    t.text = text
    if text == "" or text[:1].isspace() or text[-1:].isspace() or "  " in text:
        t.set(f"{{{XML_NS}}}space", "preserve")


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------

def _role_sty_scr(ch: str, role: str, style: Optional[str]) -> Tuple[Optional[str], Optional[str], bool]:
    if style == "bold":
        return "b", None, False
    if style == "italic":
        return "i", None, False
    if style in ("bolditalic", "bold-italic"):
        return "bi", None, False
    if role in ("vector", "matrix"):
        return "b", None, False
    if role == "tensor":
        return "bi", None, False
    if role == "blackboard":
        return "p", "double-struck", False
    if role == "fraktur":
        return "p", "fraktur", False
    if role == "script":
        return "p", "script", False
    if role == "mono":
        return "p", "monospace", False
    if role == "sans":
        return "p", "sans-serif", False
    if role in ("text", "chem-state"):
        return None, None, True
    if role in ("function", "number", "chem"):
        return "p", None, False
    if role == "variable":
        if any("\u0391" <= c <= "\u03a9" for c in ch):
            return "p", None, False
        if any(c.isalpha() for c in ch):
            return "i", None, False
        return "p", None, False
    if role in ("operator", "relation", "open", "close", "punctuation", "symbol", "space"):
        return "p", None, False
    return None, None, False


def _run(r: ET.Element, text: str, *, role: Optional[str] = None,
         style: Optional[str] = None, color: Optional[str] = None,
         sty: Optional[str] = None, scr: Optional[str] = None,
         nor: bool = False) -> ET.Element:
    if nor:
        rpr = ET.SubElement(r, m("rPr"))
        ET.SubElement(rpr, m("nor"))
    elif sty or scr:
        rpr = ET.SubElement(r, m("rPr"))
        if scr:
            _val_el(rpr, "scr", scr)
        if sty:
            _val_el(rpr, "sty", sty)
    if color:
        wrpr = ET.SubElement(r, w("rPr"))
        _val_el(wrpr, "color", str(color).lstrip("#").upper())
    t = ET.SubElement(r, m("t"))
    _add_text(t, text)
    return r


def _char_run(ch: str, node: Dict[str, Any]) -> ET.Element:
    r = ET.Element(m("r"))
    role = node.get("role") or classify_role(ch)
    style = node.get("style")
    sty, scr, nor = _role_sty_scr(ch, role, style)
    return _run(r, ch, role=role, color=node.get("color"), sty=sty, scr=scr, nor=nor)


def _split_chars(value: str) -> List[str]:
    return list(value)


_SPACE_TO_TEXT = {
    "thin": "\u2009", "medium": "\u205f", "thick": "\u2004", "quad": "\u2003",
    "negthin": "",
}


def _space_text(node: Dict[str, Any]) -> str:
    width = node.get("width") or "thin"
    if width == "custom":
        try:
            em = float(node.get("em", 0.25))
        except (TypeError, ValueError):
            em = 0.25
        if em <= 0.2:
            return "\u2009"
        if em <= 0.3:
            return "\u2005"
        if em <= 0.6:
            return "\u2004"
        return "\u2003"
    return _SPACE_TO_TEXT.get(width, "\u2009")


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------

def _emit_seq(parent: ET.Element, nodes: Optional[Iterable[Any]]) -> None:
    for raw in nodes or []:
        node = normalize_node(raw)
        _emit_node(parent, node)


def _emit_node(parent: ET.Element, node: Dict[str, Any]) -> None:
    t = node.get("type")
    if t == "row":
        _emit_seq(parent, node.get("children"))
        return
    if t == "char":
        if (node.get("props") or {}).get("alignMark"):
            _run(ET.SubElement(parent, m("r")), "&", sty="p")
            return
        value = node.get("value") or ""
        for ch in _split_chars(value):
            parent.append(_char_run(ch, node))
        return
    if t == "text":
        txt = node.get("text") or ""
        role = node.get("role") or "text"
        r = ET.SubElement(parent, m("r"))
        if role in ("function", "chem"):
            _run(r, txt, sty="p", color=node.get("color"))
        else:
            _run(r, txt, nor=True, color=node.get("color"))
        return
    if t == "space":
        text = _space_text(node)
        if text:
            r = ET.SubElement(parent, m("r"))
            _run(r, text, sty="p")
        return
    if t == "template":
        _emit_template(parent, node)
        return
    if t == "matrix":
        _emit_matrix(parent, node)
        return
    if t == "pile":
        _emit_pile(parent, node)
        return
    if t in ("accent", "overunder", "fence", "arrow", "box", "strike"):
        _emit_typed_node(parent, node)
        return
    if t == "chem-structure":
        _run(ET.SubElement(parent, m("r")), str((node.get("props") or {}).get("smiles") or ""),
             sty=None, nor=True, color=node.get("color"))
        return
    if t == "orbital":
        _run(ET.SubElement(parent, m("r")), str((node.get("props") or {}).get("config") or ""),
             nor=True, color=node.get("color"))
        return
    if t == "lewis":
        _run(ET.SubElement(parent, m("r")), str((node.get("props") or {}).get("element") or "O"),
             nor=True, color=node.get("color"))
        return
    if t == "math":
        _emit_seq(parent, node.get("children"))


def _slot_el(parent: ET.Element, tag: str, nodes: Optional[Iterable[Any]]) -> ET.Element:
    el = ET.SubElement(parent, m(tag))
    _emit_seq(el, nodes)
    return el


def _slots(node: Dict[str, Any]) -> List[List[Dict[str, Any]]]:
    return [list(s or []) for s in (node.get("slots") or [])]


def _slot(slots: List[List[Any]], i: int) -> List[Any]:
    return slots[i] if i < len(slots) else []


def _emit_template(parent: ET.Element, node: Dict[str, Any]) -> None:
    name = node.get("template")
    props = node.get("props") or {}
    slots = _slots(node)
    if name == "frac":
        f = ET.SubElement(parent, m("f"))
        variant = props.get("variant") or "bar"
        typ = props.get("ommlType")
        if typ not in ("bar", "skw", "lin", "noBar"):
            typ = {"bar": None, "noBar": "noBar", "slash": "lin", "beveled": "skw",
                   "piece": None}.get(variant, None)
        if typ and typ != "bar":
            fpr = ET.SubElement(f, m("fPr"))
            _val_el(fpr, "type", typ)
        _slot_el(f, "num", _slot(slots, 0))
        _slot_el(f, "den", _slot(slots, 1))
        return
    if name == "mixed":
        _emit_seq(parent, _slot(slots, 0))
        f = ET.SubElement(parent, m("f"))
        _slot_el(f, "num", _slot(slots, 1))
        _slot_el(f, "den", _slot(slots, 2))
        return
    if name == "binom":
        d = ET.SubElement(parent, m("d"))
        dpr = ET.SubElement(d, m("dPr"))
        _val_el(dpr, "begChr", "(")
        _val_el(dpr, "endChr", ")")
        e = ET.SubElement(d, m("e"))
        f = ET.SubElement(e, m("f"))
        fpr = ET.SubElement(f, m("fPr"))
        _val_el(fpr, "type", "noBar")
        _slot_el(f, "num", _slot(slots, 0))
        _slot_el(f, "den", _slot(slots, 1))
        return
    if name == "root":
        rad = ET.SubElement(parent, m("rad"))
        has_index = bool(props.get("index")) or (len(slots) > 1 and bool(slots[1]))
        if not has_index:
            rpr = ET.SubElement(rad, m("radPr"))
            _val_el(rpr, "degHide", "1")
            ET.SubElement(rad, m("deg"))
        else:
            _slot_el(rad, "deg", _slot(slots, 1))
        _slot_el(rad, "e", _slot(slots, 0))
        return
    if name == "longdiv":
        rad = ET.SubElement(parent, m("rad"))
        rpr = ET.SubElement(rad, m("radPr"))
        _val_el(rpr, "degHide", "1")
        ET.SubElement(rad, m("deg"))
        _slot_el(rad, "e", _slot(slots, 0))
        return
    if name == "scripts":
        base = _slot(slots, 0)
        pre = bool(props.get("pre"))
        tensor = bool(props.get("tensor")) or (pre and len(slots) >= 5)
        if tensor:
            pre_sub = _slot(slots, 1)
            pre_sup = _slot(slots, 2)
            post_sub = _slot(slots, 3)
            post_sup = _slot(slots, 4)
            spr = ET.SubElement(parent, m("sPre"))
            _slot_el(spr, "sub", pre_sub)
            _slot_el(spr, "sup", pre_sup)
            e = ET.SubElement(spr, m("e"))
            if post_sub or post_sup:
                sss = ET.SubElement(e, m("sSubSup"))
                _slot_el(sss, "e", base)
                _slot_el(sss, "sub", post_sub)
                _slot_el(sss, "sup", post_sup)
            else:
                _emit_seq(e, base)
            return
        if pre:
            spr = ET.SubElement(parent, m("sPre"))
            _slot_el(spr, "sub", _slot(slots, 1))
            _slot_el(spr, "sup", _slot(slots, 2))
            _slot_el(spr, "e", base)
            return
        sub = _slot(slots, 1)
        sup = _slot(slots, 2)
        if sub and sup:
            el = ET.SubElement(parent, m("sSubSup"))
            _slot_el(el, "e", base)
            _slot_el(el, "sub", sub)
            _slot_el(el, "sup", sup)
        elif sub:
            el = ET.SubElement(parent, m("sSub"))
            _slot_el(el, "e", base)
            _slot_el(el, "sub", sub)
        elif sup:
            el = ET.SubElement(parent, m("sSup"))
            _slot_el(el, "e", base)
            _slot_el(el, "sup", sup)
        else:
            _emit_seq(parent, base)
        return
    if name == "nary":
        op = props.get("op") or "∑"
        body = _slot(slots, 0)
        sub = _slot(slots, 1)
        sup = _slot(slots, 2)
        integral = bool(props.get("integral")) or any(c in "∫∬∭∮∯∰" for c in op)
        operator_text = bool(props.get("operatorText")) or (len(op) > 1 and not integral
                                                           and op not in BIG_OPS)
        if operator_text:
            fn = ET.SubElement(parent, m("func"))
            fname = ET.SubElement(fn, m("fName"))
            core = ET.Element(m("limLow")) if (sub and not sup) else None
            if sub and sup:
                upp = ET.SubElement(fname, m("limUpp"))
                e_el = ET.SubElement(upp, m("e"))
                low = ET.SubElement(e_el, m("limLow"))
                le = ET.SubElement(low, m("e"))
                _run(ET.SubElement(le, m("r")), op, sty="p")
                _slot_el(low, "lim", sub)
                _slot_el(upp, "lim", sup)
            elif sub:
                low = ET.SubElement(fname, m("limLow"))
                e_el = ET.SubElement(low, m("e"))
                _run(ET.SubElement(e_el, m("r")), op, sty="p")
                _slot_el(low, "lim", sub)
            elif sup:
                upp = ET.SubElement(fname, m("limUpp"))
                e_el = ET.SubElement(upp, m("e"))
                _run(ET.SubElement(e_el, m("r")), op, sty="p")
                _slot_el(upp, "lim", sup)
            else:
                _run(ET.SubElement(fname, m("r")), op, sty="p")
            _slot_el(fn, "e", body)
            return
        nary = ET.SubElement(parent, m("nary"))
        npr = ET.SubElement(nary, m("naryPr"))
        _val_el(npr, "chr", op)
        limits = props.get("limits") or "auto"
        if limits == "abovebelow" or (limits == "auto" and not integral):
            lim_loc = "undOvr"
        else:
            lim_loc = "subSup"
        _val_el(npr, "limLoc", lim_loc)
        if not sub:
            _val_el(npr, "subHide", "1")
        if not sup:
            _val_el(npr, "supHide", "1")
        _slot_el(nary, "sub", sub)
        _slot_el(nary, "sup", sup)
        _slot_el(nary, "e", body)
        return
    if name == "fence":
        _emit_fence(parent, props, slots)
        return
    if name == "cases":
        d = ET.SubElement(parent, m("d"))
        dpr = ET.SubElement(d, m("dPr"))
        _val_el(dpr, "begChr", props.get("left", "{"))
        _val_el(dpr, "endChr", props.get("right", ""))
        _val_el(dpr, "grow", "1")
        e = ET.SubElement(d, m("e"))
        arr = ET.SubElement(e, m("eqArr"))
        for row in slots:
            _slot_el(arr, "e", row)
        return
    if name in ("accent", "overunder", "arrow", "box", "strike"):
        _emit_typed_node(parent, {**node, "type": name})
        return
    if name in ("chem-formula", "chem-equation"):
        inner = _slot(slots, 0)
        if inner:
            _emit_seq(parent, inner)
        else:
            source = props.get("source") or ""
            if source:
                _run(ET.SubElement(parent, m("r")), str(source), nor=True, color=node.get("color"))
        return
    if name == "phantom":
        ph = ET.SubElement(parent, m("phant"))
        ppr = ET.SubElement(ph, m("phantPr"))
        _val_el(ppr, "show", "0")
        for flag in props.get("ommlPhantFlags") or []:
            _val_el(ppr, flag, "1")
        _slot_el(ph, "e", _slot(slots, 0))
        return
    if name == "space":
        _emit_node(parent, {"type": "space", **props})
        return
    for slot in slots:
        _emit_seq(parent, slot)


def _emit_fence(parent: ET.Element, props: Dict[str, Any], slots: List[List[Any]]) -> None:
    d = ET.SubElement(parent, m("d"))
    dpr = ET.SubElement(d, m("dPr"))
    _val_el(dpr, "begChr", props.get("left", "("))
    _val_el(dpr, "endChr", props.get("right", ")"))
    if len(slots) > 1:
        _val_el(dpr, "sepChr", props.get("middle", "|"))
    _val_el(dpr, "grow", "1")
    segs = slots if slots else [[]]
    for seg in segs:
        _slot_el(d, "e", seg)


def _emit_typed_node(parent: ET.Element, node: Dict[str, Any]) -> None:
    t = node.get("type")
    props = node.get("props") or {}
    slots = _slots(node)
    if t == "accent":
        kind = props.get("kind") or node.get("kind") or "hat"
        base = _slot(slots, 0)
        if kind == "not":
            acc = ET.SubElement(parent, m("acc"))
            apr = ET.SubElement(acc, m("accPr"))
            _val_el(apr, "chr", "/")
            _slot_el(acc, "e", base)
            return
        if kind == "prime":
            sup = ET.SubElement(parent, m("sSup"))
            _slot_el(sup, "e", base)
            sup_el = ET.SubElement(sup, m("sup"))
            _run(ET.SubElement(sup_el, m("r")), "′", sty="p")
            return
        if kind in ("underarrow", "underleftarrow"):
            chr_ = "→" if kind == "underarrow" else "←"
            g = ET.SubElement(parent, m("groupChr"))
            gpr = ET.SubElement(g, m("groupChrPr"))
            _val_el(gpr, "chr", chr_)
            _val_el(gpr, "pos", "bot")
            _val_el(gpr, "vertJc", "top")
            _slot_el(g, "e", base)
            return
        if kind in ("overarrow", "overleftarrow", "overleftrightarrow"):
            chr_ = {"overarrow": "→", "overleftarrow": "←", "overleftrightarrow": "↔"}[kind]
            g = ET.SubElement(parent, m("groupChr"))
            gpr = ET.SubElement(g, m("groupChrPr"))
            _val_el(gpr, "chr", chr_)
            _val_el(gpr, "pos", "top")
            _val_el(gpr, "vertJc", "bot")
            _slot_el(g, "e", base)
            return
        if kind in ("underdot", "undertilde"):
            if kind == "undertilde":
                bar = ET.SubElement(parent, m("bar"))
                bpr = ET.SubElement(bar, m("barPr"))
                _val_el(bpr, "pos", "bot")
                _slot_el(bar, "e", base)
                return
            chr_ = "˙"
        else:
            chr_ = props.get("ommlChr") or ACCENT_KIND_TO_CHAR.get(kind, "^")
        acc = ET.SubElement(parent, m("acc"))
        apr = ET.SubElement(acc, m("accPr"))
        _val_el(apr, "chr", chr_)
        _slot_el(acc, "e", base)
        return
    if t == "overunder":
        kind = props.get("kind") or node.get("kind") or "overline"
        base = _slot(slots, 0)
        label = _slot(slots, 1) if len(slots) > 1 else []
        if kind in ("overline", "underline"):
            bar = ET.SubElement(parent, m("bar"))
            bpr = ET.SubElement(bar, m("barPr"))
            _val_el(bpr, "pos", "top" if kind == "overline" else "bot")
            _slot_el(bar, "e", base)
            return
        if kind in ("overbrace", "underbrace"):
            top = kind == "overbrace"
            group = ET.Element(m("groupChr"))
            gpr = ET.SubElement(group, m("groupChrPr"))
            _val_el(gpr, "chr", "⏞" if top else "⏟")
            _val_el(gpr, "pos", "top" if top else "bot")
            _val_el(gpr, "vertJc", "bot" if top else "top")
            _slot_el(group, "e", base)
            if label:
                wrap = ET.SubElement(parent, m("limUpp" if top else "limLow"))
                e_el = ET.SubElement(wrap, m("e"))
                e_el.append(group)
                _slot_el(wrap, "lim", label)
            else:
                parent.append(group)
            return
        if kind in ("overarrow", "underarrow"):
            top = kind == "overarrow"
            g = ET.SubElement(parent, m("groupChr"))
            gpr = ET.SubElement(g, m("groupChrPr"))
            _val_el(gpr, "chr", "→")
            _val_el(gpr, "pos", "top" if top else "bot")
            _val_el(gpr, "vertJc", "bot" if top else "top")
            _slot_el(g, "e", base)
            return
        if kind == "overset":
            el = ET.SubElement(parent, m("limUpp"))
            _slot_el(el, "e", base)
            _slot_el(el, "lim", label)
            return
        if kind in ("underset", "stackrel"):
            el = ET.SubElement(parent, m("limLow"))
            _slot_el(el, "e", base)
            _slot_el(el, "lim", label)
            return
        bar = ET.SubElement(parent, m("bar"))
        bpr = ET.SubElement(bar, m("barPr"))
        _val_el(bpr, "pos", "top")
        _slot_el(bar, "e", base)
        return
    if t == "arrow":
        kind = props.get("kind") or "rightarrow"
        chr_ = ARROW_KIND_TO_CHAR.get(kind, "→")
        above = _slot(slots, 0) if len(slots) > 0 else []
        below = _slot(slots, 1) if len(slots) > 1 else []
        core_parent = parent
        if below:
            low = ET.SubElement(parent, m("limLow"))
            e_el = ET.SubElement(low, m("e"))
            _run(ET.SubElement(e_el, m("r")), chr_, sty="p")
            _slot_el(low, "lim", below)
            if above:
                upp = ET.SubElement(parent, m("limUpp"))
                # Move the limLow element under limUpp/e.
                parent.remove(low)
                e_el2 = ET.SubElement(upp, m("e"))
                e_el2.append(low)
                _slot_el(upp, "lim", above)
            return
        if above:
            upp = ET.SubElement(parent, m("limUpp"))
            e_el = ET.SubElement(upp, m("e"))
            _run(ET.SubElement(e_el, m("r")), chr_, sty="p")
            _slot_el(upp, "lim", above)
            return
        _run(ET.SubElement(parent, m("r")), chr_, sty="p")
        return
    if t == "box":
        body = _slot(slots, 0)
        tag = "box" if props.get("ommlTag") == "box" else "borderBox"
        el = ET.SubElement(parent, m(tag))
        flags = props.get("ommlBoxFlags") or []
        if flags:
            pr = ET.SubElement(el, m("boxPr" if tag == "box" else "borderBoxPr"))
            for flag in flags:
                _val_el(pr, flag, "1")
        _slot_el(el, "e", body)
        return
    if t == "strike":
        body = _slot(slots, 0)
        el = ET.SubElement(parent, m("borderBox"))
        bpr = ET.SubElement(el, m("borderBoxPr"))
        flags = props.get("ommlStrike")
        if not flags:
            kind = props.get("kind") or "single"
            flags = ["strikeBLTR", "strikeTLBR"] if kind == "cross" else ["strikeH"]
        for flag in flags:
            _val_el(bpr, flag, "1")
        _slot_el(el, "e", body)
        return
    if t == "fence":
        _emit_fence(parent, props, slots)
        return


def _emit_matrix(parent: ET.Element, node: Dict[str, Any]) -> None:
    props = node.get("props") or {}
    rows = node.get("rows") or []
    cells_rows: List[List[List[Any]]] = []
    for r in rows:
        cells = r.get("cells") if isinstance(r, dict) else r
        cells_rows.append([list(c or []) for c in (cells or [])])
    if not cells_rows:
        cells_rows = [[[]]]
    ncols = max(len(r) for r in cells_rows)
    cells_rows = [r + [[] for _ in range(ncols - len(r))] for r in cells_rows]
    aligns = list(props.get("colAligns") or [])
    if not aligns:
        aligns = [props.get("align") or "c"] * ncols
    while len(aligns) < ncols:
        aligns.append(aligns[-1] if aligns else "c")
    jc_map = {"l": "left", "c": "center", "r": "right", "left": "left",
              "center": "center", "right": "right"}

    table = ET.Element(m("m"))
    mpr = ET.SubElement(table, m("mPr"))
    base_jc = props.get("ommlBaseJc")
    if base_jc:
        _val_el(mpr, "baseJc", base_jc)
    mcs = ET.SubElement(mpr, m("mcs"))
    start = 0
    while start < ncols:
        end = start + 1
        while end < ncols and aligns[end] == aligns[start]:
            end += 1
        mc = ET.SubElement(mcs, m("mc"))
        mcpr = ET.SubElement(mc, m("mcPr"))
        _val_el(mcpr, "count", str(end - start))
        _val_el(mcpr, "mcJc", jc_map.get(aligns[start], "center"))
        start = end
    for row in cells_rows:
        mr = ET.SubElement(table, m("mr"))
        for cell in row:
            _slot_el(mr, "e", cell)
    fence = props.get("fence")
    if fence:
        beg, end = FENCE_MAP.get(fence, ("(", ")"))
        d = ET.SubElement(parent, m("d"))
        dpr = ET.SubElement(d, m("dPr"))
        _val_el(dpr, "begChr", beg)
        _val_el(dpr, "endChr", end)
        _val_el(dpr, "grow", "1")
        e = ET.SubElement(d, m("e"))
        e.append(table)
    else:
        parent.append(table)


def _emit_pile(parent: ET.Element, node: Dict[str, Any]) -> None:
    arr = ET.SubElement(parent, m("eqArr"))
    for row in node.get("rows") or []:
        _slot_el(arr, "e", row)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def ast_to_omml_element(ast: Any, *, display: Optional[bool] = None,
                        wrapper: Optional[str] = None) -> ET.Element:
    """Return an ``m:oMath`` element (or ``m:oMathPara`` when displayed)."""
    doc = normalize_math(ast)
    is_display = display if display is not None else doc.get("style") != "inline"
    math_el = ET.Element(m("oMath"))
    _emit_seq(math_el, doc.get("children"))
    if wrapper == "a14:m":
        a14m = ET.Element("{http://schemas.microsoft.com/office/drawing/2010/main}m")
        a14m.append(math_el)
        return a14m
    if not is_display:
        return math_el
    para = ET.Element(m("oMathPara"))
    pr = ET.SubElement(para, m("oMathParaPr"))
    jc = ((doc.get("metadata") or {}).get("omml") or {}).get("jc") or "centerGroup"
    _val_el(pr, "jc", jc)
    para.append(math_el)
    return para


def ast_to_omml(ast: Any) -> ET.Element:
    """Return an ``m:oMath`` element for the AST (inline form)."""
    return ast_to_omml_element(ast, display=False)


def ast_to_omml_para(ast: Any, *, jc: Optional[str] = None) -> ET.Element:
    doc = normalize_math(ast)
    para = ast_to_omml_element(doc, display=True)
    if jc:
        pr = para.find(m("oMathParaPr"))
        if pr is not None:
            existing = pr.find(m("jc"))
            if existing is not None:
                existing.set(m("val"), jc)
    return para


def omml_bytes(el: ET.Element) -> bytes:
    return ET.tostring(el, encoding="utf-8", xml_declaration=False)


def omml_xml(el: ET.Element) -> str:
    xml = ET.tostring(el, encoding="unicode")
    if "xmlns:w=" not in xml:
        end = xml.find(">")
        if end > 0 and xml[end - 1] == "/":
            insert_at = end - 1
        else:
            insert_at = end
        xml = xml[:insert_at] + f' xmlns:w="{W}"' + xml[insert_at:]
    return xml


def ast_to_omml_xml(ast: Any, *, display: Optional[bool] = None,
                    declaration: bool = False) -> str:
    el = ast_to_omml_element(ast, display=display)
    xml = omml_xml(el)
    if declaration:
        xml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + xml
    return xml


def ast_to_omml_lxml(ast: Any, *, display: Optional[bool] = None) -> Any:
    """Return an lxml element when lxml is installed (integration helper)."""
    from lxml import etree  # type: ignore

    xml = ast_to_omml_xml(ast, display=display)
    return etree.fromstring(xml.encode("utf-8"))


# ---------------------------------------------------------------------------
# Loss analysis
# ---------------------------------------------------------------------------

def omml_lossy_features(ast: Any) -> List[str]:
    """Features of the AST that OMML cannot express faithfully."""
    doc = normalize_math(ast)
    out: List[str] = []

    def add(name: str) -> None:
        if name not in out:
            out.append(name)

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for n in node:
                walk(n)
            return
        if not isinstance(node, dict):
            return
        t = node.get("type")
        props = node.get("props") or {}
        if t == "template":
            name = node.get("template")
            if name == "longdiv":
                add("longdiv")
            elif name == "frac":
                variant = props.get("variant") or "bar"
                if variant in ("piece", "continued"):
                    add(f"frac-{variant}")
            elif name in ("chem-formula", "chem-equation"):
                add(name)
            elif name == "phantom":
                pass
            for slot in node.get("slots") or []:
                walk(slot)
            return
        if t == "chem-structure":
            add("chem-structure")
            return
        if t == "orbital":
            add("orbital")
            return
        if t == "lewis":
            add("lewis")
            return
        if t == "box":
            if (props.get("shape") or "rect") != "rect":
                add(f"box-{props.get('shape')}")
            for slot in node.get("slots") or []:
                walk(slot)
            return
        if t == "strike":
            if (props.get("kind") or "single") in ("double", "cross"):
                add(f"strike-{props.get('kind')}")
            for slot in node.get("slots") or []:
                walk(slot)
            return
        if t == "matrix":
            if props.get("colLines") or props.get("rowLines"):
                add("matrix-partition-lines")
            if props.get("colGap") is not None or props.get("rowGap") is not None:
                add("matrix-gaps")
            for r in node.get("rows") or []:
                cells = r.get("cells") if isinstance(r, dict) else r
                for c in cells or []:
                    walk(c)
            return
        if t in ("accent", "overunder", "fence", "arrow"):
            for slot in node.get("slots") or []:
                walk(slot)
            return
        if t == "pile":
            walk(node.get("rows") or [])
            return
        if t == "row" or t == "math":
            walk(node.get("children") or [])

    walk(doc.get("children"))
    return out


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

_MATH_LOCALS = {
    "oMath", "oMathPara", "oMathParaPr", "r", "rPr", "t", "f", "fPr", "num", "den",
    "rad", "radPr", "deg", "e", "sSup", "sSupPr", "sSub", "sSubPr", "sSubSup",
    "sSubSupPr", "sPre", "sPrePr", "nary", "naryPr", "chr", "limLoc", "grow",
    "subHide", "supHide", "d", "dPr", "begChr", "sepChr", "endChr", "m", "mPr",
    "mcs", "mc", "mcPr", "count", "mcJc", "mr", "eqArr", "eqArrPr", "acc", "accPr",
    "bar", "barPr", "pos", "groupChr", "groupChrPr", "vertJc", "limLow", "limLowPr",
    "limUpp", "limUppPr", "func", "funcPr", "fName", "box", "boxPr", "borderBox",
    "borderBoxPr", "phant", "phantPr", "show", "zeroWid", "zeroAsc", "zeroDesc",
    "transp", "accPr", "nor", "lit", "scr", "sty", "type", "degHide", "jc",
    "ctrlPr", "aln", "brk", "baseJc", "plcHide", "rSpRule", "cGpRule", "rSp",
    "cSp", "cGp", "opEmu", "noBreak", "dAln", "alnScr", "hideTop", "hideBot",
    "hideLeft", "hideRight", "strikeH", "strikeV", "strikeBLTR", "strikeTLBR",
    "sub", "sup", "lim", "fName",
}

_VALID_STY = {"p", "b", "i", "bi"}
_VALID_SCR = {"roman", "script", "fraktur", "double-struck", "sans-serif", "monospace"}
_VALID_FTYPE = {"bar", "skw", "lin", "noBar"}
_VALID_JC = {"center", "centerGroup", "left", "right"}
_VALID_MCJC = {"center", "inside", "left", "outside", "right"}
_VALID_LIMLOC = {"subSup", "undOvr"}
_VALID_POS = {"top", "bot"}
_BOOL_VALUES = {"0", "1", "true", "false", "on", "off"}

_SLOT_RULES = {
    "f": [("num", "req"), ("den", "req")],
    "rad": [("deg", "opt"), ("e", "req")],
    "sSup": [("e", "req"), ("sup", "req")],
    "sSub": [("e", "req"), ("sub", "req")],
    "sSubSup": [("e", "req"), ("sub", "req"), ("sup", "req")],
    "sPre": [("sub", "req"), ("sup", "req"), ("e", "req")],
    "nary": [("sub", "req"), ("sup", "req"), ("e", "req")],
    "d": [("e", "req+")],
    "m": [("mr", "req+")],
    "mr": [("e", "req+")],
    "eqArr": [("e", "req+")],
    "acc": [("e", "req")],
    "bar": [("e", "req")],
    "func": [("fName", "req"), ("e", "req")],
    "limLow": [("e", "req"), ("lim", "req")],
    "limUpp": [("e", "req"), ("lim", "req")],
    "box": [("e", "req")],
    "borderBox": [("e", "req")],
    "groupChr": [("e", "req")],
    "phant": [("e", "req")],
}

_PR_SETS = {
    "fPr": {"type", "ctrlPr"},
    "radPr": {"degHide", "ctrlPr"},
    "naryPr": {"chr", "limLoc", "grow", "subHide", "supHide", "ctrlPr"},
    "dPr": {"begChr", "sepChr", "endChr", "grow", "shp", "ctrlPr"},
    "accPr": {"chr", "ctrlPr"},
    "barPr": {"pos", "ctrlPr"},
    "groupChrPr": {"chr", "pos", "vertJc", "ctrlPr"},
    "funcPr": {"ctrlPr"},
    "limLowPr": {"ctrlPr"},
    "limUppPr": {"ctrlPr"},
    "boxPr": {"opEmu", "noBreak", "dAln", "alnScr", "ctrlPr"},
    "borderBoxPr": {"hideTop", "hideBot", "hideLeft", "hideRight", "strikeH",
                    "strikeV", "strikeBLTR", "strikeTLBR", "ctrlPr"},
    "phantPr": {"show", "zeroWid", "zeroAsc", "zeroDesc", "transp", "ctrlPr"},
    "sSupPr": {"ctrlPr"},
    "sSubPr": {"ctrlPr"},
    "sSubSupPr": {"ctrlPr"},
    "sPrePr": {"ctrlPr"},
    "eqArrPr": {"baseJc", "maxDist", "objDist", "rSpRule", "rSp", "ctrlPr"},
    "mPr": {"baseJc", "plcHide", "rSpRule", "cGpRule", "rSp", "cSp", "cGp", "mcs",
            "ctrlPr"},
    "oMathParaPr": {"jc", "ctrlPr"},
    "rPr": {"nor", "lit", "scr", "sty", "brk", "aln", "ctrlPr"},
    "mcPr": {"count", "mcJc"},
    "mcs": {"mc"},
}


def _check_bool_attrs(el: ET.Element, errors: List[str], path: str) -> None:
    for k, v in el.attrib.items():
        if _local(k) == "val" and _local(el.tag) in (
                "degHide", "grow", "subHide", "supHide", "nor", "lit", "show",
                "zeroWid", "zeroAsc", "zeroDesc", "transp", "strikeH", "strikeV",
                "strikeBLTR", "strikeTLBR", "hideTop", "hideBot", "hideLeft",
                "hideRight", "opEmu", "noBreak", "dAln", "alnScr", "plcHide"):
            if str(v).lower() not in _BOOL_VALUES:
                errors.append(f"{path}/{_local(el.tag)}: invalid boolean value {v!r}")


def _validate_tree(el: ET.Element, errors: List[str], warnings: List[str],
                   path: str, *, strict: bool) -> None:
    tag = el.tag
    if not isinstance(tag, str):
        return
    uri = _ns(tag)
    name = _local(tag)
    here = f"{path}/{name}" if path else name
    if uri == "http://schemas.openxmlformats.org/drawingml/2006/main" and name == "rPr":
        return
    if uri not in (M, W):
        errors.append(f"{here}: unexpected namespace {uri!r}")
        return
    if uri == W:
        if name != "rPr":
            errors.append(f"{here}: only w:rPr may appear inside math")
        return
    if name not in _MATH_LOCALS:
        msg = f"{here}: unknown math element m:{name}"
        if strict:
            errors.append(msg)
        else:
            warnings.append(msg)
        return
    _check_bool_attrs(el, errors, here)
    if name == "r":
        allowed = {"rPr", "t", "brk", "aln"}
        for c in el:
            if not isinstance(c.tag, str):
                continue
            cname = _local(c.tag)
            curi = _ns(c.tag)
            if curi == W and cname != "rPr":
                errors.append(f"{here}: only w:rPr is allowed in a math run")
            elif curi == M and cname not in allowed:
                errors.append(f"{here}: unexpected child m:{cname}")
            elif curi == "http://schemas.openxmlformats.org/drawingml/2006/main" and cname == "rPr":
                continue
            elif curi not in (M, W):
                errors.append(f"{here}: unexpected child namespace {curi!r}")
        if not any(_local(c.tag) == "t" for c in el if isinstance(c.tag, str)) and \
                not any(_local(c.tag) in ("aln", "brk") for c in el if isinstance(c.tag, str)):
            errors.append(f"{here}: math run has no m:t content")
    if name in _PR_SETS:
        allowed = _PR_SETS[name]
        for c in el:
            if not isinstance(c.tag, str):
                continue
            cname = _local(c.tag)
            if _ns(c.tag) == W and cname == "rPr" and name == "ctrlPr":
                continue
            if cname not in allowed:
                errors.append(f"{here}: unexpected property m:{cname}")
            if cname == "ctrlPr":
                continue
            if cname in ("type",):
                v = c.get(m("val"))
                if v not in _VALID_FTYPE:
                    errors.append(f"{here}/type: invalid value {v!r}")
            elif cname == "sty":
                v = c.get(m("val"))
                if v not in _VALID_STY:
                    errors.append(f"{here}/sty: invalid value {v!r}")
            elif cname == "scr":
                v = c.get(m("val"))
                if v not in _VALID_SCR:
                    errors.append(f"{here}/scr: invalid value {v!r}")
            elif cname == "limLoc":
                v = c.get(m("val"))
                if v not in _VALID_LIMLOC:
                    errors.append(f"{here}/limLoc: invalid value {v!r}")
            elif cname == "pos":
                v = c.get(m("val"))
                if v not in _VALID_POS:
                    errors.append(f"{here}/pos: invalid value {v!r}")
            elif cname == "jc":
                v = c.get(m("val"))
                if v not in _VALID_JC:
                    errors.append(f"{here}/jc: invalid value {v!r}")
            elif cname == "mcJc":
                v = c.get(m("val"))
                if v not in _VALID_MCJC:
                    errors.append(f"{here}/mcJc: invalid value {v!r}")
            elif cname == "count":
                v = c.get(m("val"))
                if v is None or not str(v).isdigit() or int(v) < 1:
                    errors.append(f"{here}/count: invalid value {v!r}")
    if name == "oMathPara":
        children = [c for c in el if isinstance(c.tag, str)]
        idx = 0
        if idx < len(children) and _local(children[idx].tag) == "oMathParaPr":
            idx += 1
        maths = children[idx:]
        if not maths:
            errors.append(f"{here}: requires at least one m:oMath")
        for c in maths:
            if _ns(c.tag) != M or _local(c.tag) != "oMath":
                errors.append(f"{here}: unexpected child {_local(c.tag)}")
    if name == "mc":
        children = [c for c in el if isinstance(c.tag, str)]
        if not any(_local(c.tag) == "mcPr" for c in children):
            errors.append(f"{here}: m:mc requires m:mcPr")
    if name in _SLOT_RULES:
        expected = _SLOT_RULES[name]
        children = [c for c in el if isinstance(c.tag, str)]
        # Optional property element first (name + "Pr" for every math structure).
        if children and _local(children[0].tag) == f"{name}Pr":
            children = children[1:]
        pos = 0
        for slot_name, rule in expected:
            if rule == "req+":
                count = 0
                while pos < len(children) and _local(children[pos].tag) == slot_name:
                    pos += 1
                    count += 1
                if count == 0:
                    errors.append(f"{here}: missing m:{slot_name}")
            elif rule == "req":
                if pos >= len(children) or _local(children[pos].tag) != slot_name:
                    errors.append(f"{here}: expected m:{slot_name}")
                    continue
                pos += 1
            else:
                if pos < len(children) and _local(children[pos].tag) == slot_name:
                    pos += 1
        if pos < len(children):
            extras = ", ".join(_local(c.tag) for c in children[pos:])
            errors.append(f"{here}: unexpected or out-of-order child {extras}")
    for c in el:
        if isinstance(c.tag, str):
            _validate_tree(c, errors, warnings, here, strict=strict)


def validate_omml(omml: Any, *, strict: bool = False) -> Dict[str, Any]:
    """Validate OMML XML or an element tree against OOXML math structure."""
    errors: List[str] = []
    warnings: List[str] = []
    xml_text: Optional[str] = None
    if isinstance(omml, (bytes, bytearray)):
        xml_text = bytes(omml).decode("utf-8", "replace")
        try:
            root = ET.fromstring(bytes(omml))
        except ET.ParseError as exc:
            return {"ok": False, "errors": [f"XML parse error: {exc}"], "warnings": [], "stats": {}}
    elif isinstance(omml, str):
        xml_text = omml
        try:
            root = ET.fromstring(omml)
        except ET.ParseError as exc:
            return {"ok": False, "errors": [f"XML parse error: {exc}"], "warnings": [], "stats": {}}
    else:
        root = omml
    root_tag = getattr(root, "tag", None)
    if not isinstance(root_tag, str):
        return {"ok": False, "errors": ["empty element"], "warnings": [], "stats": {}}
    root_name = _local(root_tag)
    if _ns(root_tag) != M or root_name not in ("oMath", "oMathPara"):
        errors.append("root must be m:oMath or m:oMathPara in the math namespace")
    if xml_text is not None:
        if re.search(r"<(?:ns\d+|[\w.-]+):oMath", xml_text) and not re.search(r"<m:oMath", xml_text):
            warnings.append("serialised OMML does not use the conventional m: prefix")
        if "xmlns:m=" not in xml_text and "xmlns:m " not in xml_text and "&lt;m" not in xml_text:
            warnings.append("serialised OMML has no xmlns:m declaration")
    _validate_tree(root, errors, warnings, "", strict=strict)
    counts: Dict[str, int] = {}
    total = 0
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        total += 1
        nm = _local(el.tag)
        counts[nm] = counts.get(nm, 0) + 1
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "stats": {"elements": total, "counts": counts}}


__all__ = [
    "ast_to_omml", "ast_to_omml_element", "ast_to_omml_para", "ast_to_omml_xml",
    "ast_to_omml_lxml", "omml_xml", "omml_bytes", "validate_omml",
    "omml_lossy_features", "M", "W",
]
