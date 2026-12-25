"""OMML <-> Formularly AST conversion (lossless for everything OMML can hold).

The equation editor's AST is JSON: a ``math`` root whose ``children`` are
``char`` / ``text`` / ``space`` nodes and structured nodes (templates, fences,
matrices, accents, ...).  Reading native Word equations and writing optional
Word equations back both go through this module, so an equation that has been
in Word keeps its structure and its source OMML in the payload.
"""
from __future__ import annotations

import copy
from typing import Any, Dict, Iterable, List, Optional

from lxml import etree

from .contract import M, W, clark

AST_VERSION = 1

BIG_OPS = set("∑∏∐∫∬∭⨌∮∯∰⋃⋂⋁⋀⨁⨂⨀⨄⨆")
BINARY = set("+-−±∓×÷·⋅∗∘∗⊙⊗⊕∖∧∨∩∪")
RELATIONS = set("=<>≤≥≠≈≡∼≃≅∝∈∉⊂⊃⊆⊇→←↔⇒⇐⇔↦⟶⟵⟷∣∥⊥")
OPENERS = set("([{⟨⌈⌊|‖")
CLOSERS = set(")]}⟩⌉⌋|‖")
PUNCT = set(",;:!?.。،")


def _m(name: str) -> str:
    return clark(M, name)


def _w(name: str) -> str:
    return clark(W, name)


def _children(el: etree._Element) -> List[etree._Element]:
    return [c for c in el if isinstance(c.tag, str)]


def _child(el: etree._Element, name: str) -> Optional[etree._Element]:
    for c in _children(el):
        if c.tag == _m(name) or c.tag == _w(name) or c.tag.rsplit("}", 1)[-1] == name:
            return c
    return None


def _children_named(el: etree._Element, name: str) -> List[etree._Element]:
    return [c for c in _children(el) if c.tag.rsplit("}", 1)[-1] == name]


def _val(el: Optional[etree._Element], name: str, default: str = "") -> str:
    if el is None:
        return default
    c = _child(el, name)
    if c is None:
        return default
    for key in (_m("val"), "val", _w("val")):
        if key in c.attrib:
            return c.attrib[key]
    return default


def _text_of(el: etree._Element) -> str:
    return "".join((n.text or "") for n in el.iter()
                   if isinstance(n.tag, str) and n.tag.rsplit("}", 1)[-1] == "t")


# --- AST constructors --------------------------------------------------------
def classify_role(ch: str) -> str:
    if not ch:
        return "symbol"
    if ch == " ":
        return "space"
    if ch.isdigit():
        return "number"
    if ch in BIG_OPS or ch in BINARY:
        return "operator"
    if ch in RELATIONS:
        return "relation"
    if ch in OPENERS:
        return "open"
    if ch in CLOSERS:
        return "close"
    if ch in PUNCT:
        return "punctuation"
    if ch.isalpha():
        return "variable"
    return "symbol"


def char(value: str, role: Optional[str] = None, **extra: Any) -> Dict[str, Any]:
    node: Dict[str, Any] = {"type": "char", "value": value,
                            "role": role or classify_role(value)}
    node.update({k: v for k, v in extra.items() if v is not None})
    return node


def text_node(text: str, role: str = "text") -> Dict[str, Any]:
    return {"type": "text", "text": text, "role": role}


def space_node(width: str = "custom", em: Optional[float] = None) -> Dict[str, Any]:
    node: Dict[str, Any] = {"type": "space"}
    if width:
        node["width"] = width
    if em is not None:
        node["em"] = em
    return node


def template(name: str, slots: List[List[Dict[str, Any]]], **props: Any) -> Dict[str, Any]:
    return {"type": "template", "template": name,
            "slots": [[copy.deepcopy(n) for n in slot] for slot in slots],
            "props": {k: v for k, v in props.items() if v is not None}}


def create_math(children: List[Dict[str, Any]], *, style: str = "display") -> Dict[str, Any]:
    return {"version": AST_VERSION, "type": "math",
            "style": "inline" if style == "inline" else "display",
            "children": children}


def ast_plain_text(ast: Optional[Dict[str, Any]]) -> str:
    if not ast:
        return ""

    def render(node: Any) -> str:
        if isinstance(node, list):
            return "".join(render(n) for n in node)
        if not isinstance(node, dict):
            return ""
        t = node.get("type")
        if t == "char":
            return str(node.get("value", ""))
        if t == "text":
            return str(node.get("text", ""))
        if t == "space":
            return " "
        if t in ("math", "row"):
            return render(node.get("children", []))
        if t == "matrix":
            rows = []
            for row in node.get("rows", []):
                cells = row.get("cells", []) if isinstance(row, dict) else row
                rows.append(" ".join(render(cell) for cell in cells))
            return "; ".join(rows)
        if t == "pile":
            return "; ".join(render(row) for row in node.get("rows", []))
        if "slots" in node:
            return "".join(render(slot) for slot in node.get("slots", []))
        if "children" in node:
            return render(node.get("children", []))
        return ""

    if isinstance(ast, dict) and ast.get("type") == "math":
        return render(ast.get("children", []))
    return render(ast)


# --- OMML -> AST -------------------------------------------------------------
def _split_run_text(text: str, *, style: Optional[str], scr: Optional[str],
                    nor: bool, color: Optional[str]) -> List[Dict[str, Any]]:
    if nor:
        return [text_node(text, "text")]
    out: List[Dict[str, Any]] = []
    for ch in text:
        if ch == " ":
            out.append(space_node("custom", 0.25))
            continue
        role: Optional[str] = None
        if style == "p":
            role = "number" if ch.isdigit() else ("function" if ch.isalpha() else None)
        elif style == "b":
            role = "vector"
        elif style == "bi":
            role = "tensor"
        elif scr == "double-struck":
            role = "blackboard"
        elif scr == "fraktur":
            role = "fraktur"
        elif scr == "script":
            role = "script"
        elif scr == "monospace":
            role = "mono"
        elif scr == "sans-serif":
            role = "sans"
        node = char(ch, role, color=color)
        out.append(node)
    return out


def _parse_children(el: etree._Element, ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for k in _children(el):
        out.extend(_parse_el(k, ctx))
    return out


def _seq_from(el: etree._Element, name: Optional[str], ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    c = _child(el, name) if name else el
    return _parse_children(c, ctx) if c is not None else []


_ACCENTS = {
    "˙": "dot", "¨": "ddot", "⃛": "dddot", "^": "hat", "ˆ": "hat", "~": "tilde",
    "˜": "tilde", "¯": "bar", "→": "overrightarrow", "←": "overleftarrow",
    "↔": "overleftrightarrow", "ˇ": "check", "˘": "breve", "˚": "ring",
    "/": "not",
}
_ARROWS = {
    "→": "rightarrow", "←": "leftarrow", "↔": "leftrightarrow",
    "⇒": "Rightarrow", "⇐": "Leftarrow", "⇔": "Leftrightarrow",
    "↦": "mapsto", "⇌": "equilibrium", "⟶": "longrightarrow",
}
_LIMIT_WORDS = {"lim", "max", "min", "sup", "inf"}


def _parse_el(el: etree._Element, ctx: Dict[str, Any]) -> List[Dict[str, Any]]:
    tag = el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""
    if tag in ("oMath", "oMathPara"):
        return _parse_children(el, ctx)
    if tag == "r":
        t = _child(el, "t")
        text = _text_of(t) if t is not None else ""
        if text == "" and t is None:
            return []
        rpr = _child(el, "rPr")
        nor = False
        sty = None
        scr = None
        if rpr is not None:
            nor = _child(rpr, "nor") is not None
            sty = _val(rpr, "sty", "") or None
            scr = _val(rpr, "scr", "") or None
        color = None
        wrpr = _child(el, "rPr")
        for candidate in _children(el):
            if candidate.tag == clark(W, "rPr"):
                wrpr = candidate
                break
        if wrpr is not None:
            for c in _children(wrpr):
                if c.tag.rsplit("}", 1)[-1] == "color":
                    color = c.get(clark(W, "val")) or c.get("val")
        nodes = _split_run_text(text, style=sty, scr=scr, nor=nor, color=color)
        return nodes
    if tag == "f":
        fpr = _child(el, "fPr")
        typ = _val(fpr, "type", "bar") if fpr is not None else "bar"
        num = _seq_from(el, "num", ctx)
        den = _seq_from(el, "den", ctx)
        if typ == "noBar":
            return [template("binom", [num, den])]
        variant = "bar" if typ == "noBar" else ("slash" if typ == "lin" else ("beveled" if typ == "skw" else "bar"))
        return [template("frac", [num, den], variant=variant)]
    if tag == "rad":
        radpr = _child(el, "radPr")
        hide = _val(radpr, "degHide", "0") if radpr is not None else "0"
        deg = _seq_from(el, "deg", ctx)
        body = _seq_from(el, "e", ctx)
        if hide in ("1", "true") or not deg:
            return [template("root", [body], index=False)]
        return [template("root", [body, deg], index=True)]
    if tag in ("sSup", "sSub", "sSubSup", "sPre"):
        base = _seq_from(el, "e", ctx)
        sub = [] if tag == "sSup" else _seq_from(el, "sub", ctx)
        sup = [] if tag == "sSub" else _seq_from(el, "sup", ctx)
        props: Dict[str, Any] = {"hasSub": bool(sub), "hasSup": bool(sup)}
        if tag == "sPre":
            props["pre"] = True
        return [template("scripts", [base, sub, sup], **props)]
    if tag == "nary":
        npr = _child(el, "naryPr")
        op = (_val(npr, "chr", "∫") or "∫") if npr is not None else "∫"
        loc = _val(npr, "limLoc", "subSup") if npr is not None else "subSup"
        sub = _seq_from(el, "sub", ctx)
        sup = _seq_from(el, "sup", ctx)
        body = _seq_from(el, "e", ctx)
        integral = any(c in op for c in "∫∬∭∮∯∰")
        return [template("nary", [body, sub, sup, [], []], op=op,
                         limits="abovebelow" if loc == "undOvr" else "scripts",
                         integral=integral)]
    if tag == "d":
        dpr = _child(el, "dPr")
        beg = (_val(dpr, "begChr", "(") or "") if dpr is not None else "("
        end = (_val(dpr, "endChr", ")") or "") if dpr is not None else ")"
        sep = (_val(dpr, "sepChr", "|") or "|") if dpr is not None else "|"
        segs = [_parse_children(x, ctx) for x in _children_named(el, "e")]
        if (len(segs) == 1 and len(segs[0]) == 1 and segs[0][0].get("type") == "pile"):
            pile = segs[0][0]
            return [template("cases", pile.get("rows", []), left=beg, right=end)]
        if len(segs) <= 1:
            return [template("fence", [segs[0] if segs else []], left=beg, right=end)]
        return [template("fence", segs, left=beg, right=end, middle=sep)]
    if tag == "m":
        rows: List[List[List[Dict[str, Any]]]] = []
        for mr in _children_named(el, "mr"):
            rows.append([_parse_children(x, ctx) for x in _children_named(mr, "e")])
        max_cols = max([len(r) for r in rows] + [1])
        grid = [r + [[] for _ in range(max_cols - len(r))] for r in rows] or [[[]]]
        col_aligns: List[str] = []
        mpr = _child(el, "mPr")
        if mpr is not None:
            mcs = _child(mpr, "mcs")
            if mcs is not None:
                for mc_el in _children_named(mcs, "mc"):
                    mcpr = _child(mc_el, "mcPr")
                    try:
                        count = int(_val(mcpr, "count", "1"))
                    except ValueError:
                        count = 1
                    jc = _val(mcpr, "mcJc", "center")
                    align = {"left": "l", "center": "c", "right": "r"}.get(jc, "c")
                    col_aligns.extend([align] * count)
        return [{"type": "matrix",
                 "rows": [{"cells": [cell for cell in row]} for row in grid],
                 "props": {"fence": None, "align": (col_aligns[0] if col_aligns else "c"),
                           "colAligns": col_aligns}}]
    if tag == "eqArr":
        rows = [_parse_children(x, ctx) for x in _children_named(el, "e")]
        has_amp = any(isinstance(n, dict) and n.get("type") == "char" and n.get("value") == "&"
                      for r in rows for n in r)
        return [{"type": "pile", "rows": rows or [[]],
                 "props": {"align": "al" if has_amp else "c"}}]
    if tag == "acc":
        accpr = _child(el, "accPr")
        ch = _val(accpr, "chr", "^") if accpr is not None else "^"
        kind = _ACCENTS.get(ch, "hat")
        return [template("accent", [_seq_from(el, "e", ctx)], kind=kind)]
    if tag == "bar":
        bpr = _child(el, "barPr")
        pos = _val(bpr, "pos", "top") if bpr is not None else "top"
        return [template("overunder", [_seq_from(el, "e", ctx)],
                         kind="underline" if pos == "bot" else "overline")]
    if tag == "groupChr":
        gpr = _child(el, "groupChrPr")
        ch = _val(gpr, "chr", "⏞") if gpr is not None else "⏞"
        pos = _val(gpr, "pos", "top") if gpr is not None else "top"
        kind = "underbrace" if pos == "bot" else "overbrace"
        if ch == "→":
            kind = "underarrow" if pos == "bot" else "overarrow"
        elif ch == "←":
            kind = "underleftarrow" if pos == "bot" else "overleftarrow"
        return [template("overunder", [_seq_from(el, "e", ctx)], kind=kind)]
    if tag in ("limLow", "limUpp"):
        base = _seq_from(el, "e", ctx)
        lim = _seq_from(el, "lim", ctx)
        base_text = ast_plain_text({"type": "math", "children": base})
        is_over = tag == "limUpp"
        if base_text in BIG_OPS or base_text.strip() in _LIMIT_WORDS:
            return [template("nary", [[], [] if is_over else lim, lim if is_over else [], [], []],
                             op=base_text.strip() or base_text,
                             limits="abovebelow",
                             operatorText=base_text.strip() not in BIG_OPS,
                             integral=("/" in base_text or "∫" in base_text))]
        joined = "".join(str(n.get("value", "")) for n in base
                         if isinstance(n, dict) and n.get("type") == "char")
        if any(c in "→←↔⇒⇐⇔⇌⟶" for c in joined):
            kind = _ARROWS.get(joined, "rightarrow")
            return [template("arrow", [lim if is_over else [], [] if is_over else lim],
                             kind=kind)]
        if len(base) == 1 and base[0].get("type") == "template" and base[0].get("template") == "overunder":
            node = copy.deepcopy(base[0])
            node["slots"][1] = lim
            return [node]
        return [template("overunder", [base, lim],
                         kind="overset" if is_over else "underset")]
    if tag == "func":
        fname = _child(el, "fName")
        body = _seq_from(el, "e", ctx)
        if fname is not None:
            names = _parse_children(fname, ctx)
            if len(names) == 1 and names[0].get("template") == "nary":
                names[0]["slots"][0] = body
                return names
            return names + body
        return body
    if tag in ("borderBox", "box"):
        return [{"type": "box", "slots": [_seq_from(el, "e", ctx)], "props": {"kind": "rect"}}]
    if tag == "phant":
        ppr = _child(el, "phantPr")
        show = _val(ppr, "show", "1") if ppr is not None else "1"
        body = _seq_from(el, "e", ctx)
        if show == "0":
            return [template("phantom", [body])]
        return body
    if tag in ("rPr", "ctrlPr", "oMathParaPr", "sSupPr", "sSubPr", "sSubSupPr",
               "sPrePr", "fPr", "radPr", "naryPr", "dPr", "mPr", "eqArrPr",
               "accPr", "barPr", "groupChrPr", "funcPr", "borderBoxPr", "phantPr",
               "mcPr", "mcs", "mr"):
        return []
    return _parse_children(el, ctx)


def omml_to_ast(el: etree._Element, *, kind: Optional[str] = None) -> Dict[str, Any]:
    """Convert an OMML element (``m:oMath``/``m:oMathPara``) to a Formularly AST."""
    child_nodes: List[Dict[str, Any]] = []
    local = el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""
    if local == "oMathPara":
        inner = _child(el, "oMath")
        if inner is not None:
            child_nodes = _parse_children(inner, {})
        else:
            child_nodes = _parse_children(el, {})
    else:
        child_nodes = _parse_children(el, {})
    style = kind or ("display" if local == "oMathPara" else "display")
    return create_math(child_nodes, style=style)


# --- AST -> OMML -------------------------------------------------------------
def _esc(s: str) -> str:
    return s


def _run_props(node: Dict[str, Any]) -> etree._Element:
    role = node.get("role")
    nor = False
    sty: Optional[str] = None
    scr: Optional[str] = None
    value = str(node.get("value", ""))
    if role in ("text", "chem-state"):
        nor = True
    elif role in ("vector", "matrix"):
        sty = "b"
    elif role == "tensor":
        sty = "bi"
    elif role == "blackboard":
        scr, sty = "double-struck", "p"
    elif role == "fraktur":
        scr, sty = "fraktur", "p"
    elif role == "script":
        scr, sty = "script", "p"
    elif role == "mono":
        scr, sty = "monospace", "p"
    elif role == "sans":
        scr, sty = "sans-serif", "p"
    elif role in ("function", "number", "chem", "operator", "relation", "open",
                  "close", "punctuation", "symbol", "space"):
        sty = "p"
    elif role == "variable":
        if any("\u0391" <= ch <= "\u03a9" for ch in value):
            sty = "p"
        elif any(ch.isalpha() for ch in value):
            sty = "i"
        else:
            sty = "p"
    if node.get("style") == "bold":
        sty = "b"
    elif node.get("style") == "italic":
        sty = "i"
    rpr = etree.Element(_m("rPr"))
    if nor:
        etree.SubElement(rpr, _m("nor"))
    if scr:
        el = etree.SubElement(rpr, _m("scr"))
        el.set(_m("val"), scr)
    if sty:
        el = etree.SubElement(rpr, _m("sty"))
        el.set(_m("val"), sty)
    wrpr = etree.Element(_w("rPr"))
    fonts = etree.SubElement(wrpr, _w("rFonts"))
    for attr in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(_w(attr), "Cambria Math")
    color = node.get("color")
    if color:
        cel = etree.SubElement(wrpr, _w("color"))
        cel.set(_w("val"), str(color).replace("#", ""))
    return rpr, wrpr  # type: ignore[return-value]


def _m_run(text: str, node: Optional[Dict[str, Any]] = None) -> etree._Element:
    node = node or {}
    r = etree.Element(_m("r"))
    rpr, wrpr = _run_props(node)
    if len(rpr):
        r.append(rpr)
    r.append(wrpr)
    t = etree.SubElement(r, _m("t"))
    t.text = text
    t.set(clark("http://www.w3.org/XML/1998/namespace", "space"), "preserve")
    return r


def _ctrl() -> etree._Element:
    ctrl = etree.Element(_m("ctrlPr"))
    wrpr = etree.SubElement(ctrl, _w("rPr"))
    fonts = etree.SubElement(wrpr, _w("rFonts"))
    fonts.set(_w("ascii"), "Cambria Math")
    fonts.set(_w("hAnsi"), "Cambria Math")
    return ctrl


def _sub(parent: etree._Element, name: str) -> etree._Element:
    return etree.SubElement(parent, _m(name))


def _serialize_children(nodes: Optional[Iterable[Dict[str, Any]]]) -> List[etree._Element]:
    out: List[etree._Element] = []
    for n in nodes or []:
        out.extend(_serialize_node(n))
    return out


def _e(nodes: Optional[Iterable[Dict[str, Any]]]) -> etree._Element:
    el = etree.Element(_m("e"))
    for child in _serialize_children(nodes):
        el.append(child)
    return el


def _val_el(tag: str, value: str) -> etree._Element:
    el = etree.Element(_m(tag))
    el.set(_m("val"), value)
    return el


_ACCENT_CHARS = {
    "dot": "˙", "ddot": "¨", "ddot2": "¨", "dddot": "⃛", "hat": "^",
    "widehat": "^", "tilde": "~", "widetilde": "~", "bar": "¯", "vec": "→",
    "check": "ˇ", "breve": "˘", "ring": "˚", "overrightarrow": "→",
    "overleftarrow": "←", "overleftrightarrow": "↔",
}
_ARROW_CHARS = {
    "rightarrow": "→", "leftarrow": "←", "leftrightarrow": "↔",
    "Rightarrow": "⇒", "Leftarrow": "⇐", "Leftrightarrow": "⇔",
    "mapsto": "↦", "rightharpoonup": "⇀", "leftharpoonup": "↼",
    "equilibrium": "⇌", "longrightarrow": "⟶", "longleftarrow": "⟵",
    "longleftrightarrow": "⟷", "longequal": "=",
}


def _serialize_template(n: Dict[str, Any]) -> List[etree._Element]:
    t = n.get("template")
    p = n.get("props") or {}
    s = n.get("slots") or []
    def slot(i: int) -> List[Dict[str, Any]]:
        return s[i] if i < len(s) else []
    if t == "frac":
        variant = p.get("variant", "bar")
        typ = "skw" if variant in ("slash", "beveled") else "bar"
        f = etree.Element(_m("f"))
        fpr = _sub(f, "fPr")
        fpr.append(_val_el("type", typ))
        fpr.append(_ctrl())
        num = _sub(f, "num")
        for el in _serialize_children(slot(0)):
            num.append(el)
        den = _sub(f, "den")
        for el in _serialize_children(slot(1)):
            den.append(el)
        return [f]
    if t == "mixed":
        return [_m_run(ast_plain_text({"type": "math", "children": slot(0)}),
                       {"role": "number"})] + _serialize_template(
            {"template": "frac", "slots": [slot(1), slot(2)], "props": {}})
    if t == "binom":
        d = etree.Element(_m("d"))
        dpr = _sub(d, "dPr")
        dpr.append(_val_el("begChr", "("))
        dpr.append(_val_el("endChr", ")"))
        e = _sub(d, "e")
        f = etree.Element(_m("f"))
        fpr = _sub(f, "fPr")
        fpr.append(_val_el("type", "noBar"))
        num = _sub(f, "num")
        for el in _serialize_children(slot(0)):
            num.append(el)
        den = _sub(f, "den")
        for el in _serialize_children(slot(1)):
            den.append(el)
        e.append(f)
        return [d]
    if t in ("root", "longdiv"):
        has_index = bool(p.get("index")) or len(s) > 1
        rad = etree.Element(_m("rad"))
        radpr = _sub(rad, "radPr")
        if t == "longdiv" or not has_index:
            radpr.append(_val_el("degHide", "1"))
        radpr.append(_ctrl())
        deg = _sub(rad, "deg")
        if has_index and t == "root":
            for el in _serialize_children(slot(1)):
                deg.append(el)
        e = _sub(rad, "e")
        for el in _serialize_children(slot(0)):
            e.append(el)
        return [rad]
    if t == "scripts":
        base = _serialize_children(slot(0))
        sub = slot(1)
        sup = slot(2)
        if p.get("pre"):
            spre = etree.Element(_m("sPre"))
            spre.append(_ctrl())
            sub_el = _sub(spre, "sub")
            for el in _serialize_children(sub):
                sub_el.append(el)
            sup_el = _sub(spre, "sup")
            for el in _serialize_children(sup):
                sup_el.append(el)
            e_el = _sub(spre, "e")
            for el in base:
                e_el.append(el)
            return [spre]
        if sub and sup:
            sss = etree.Element(_m("sSubSup"))
            sss.append(_ctrl())
            e_el = _sub(sss, "e")
            for el in base:
                e_el.append(el)
            sub_el = _sub(sss, "sub")
            for el in _serialize_children(sub):
                sub_el.append(el)
            sup_el = _sub(sss, "sup")
            for el in _serialize_children(sup):
                sup_el.append(el)
            return [sss]
        if sub:
            ss = etree.Element(_m("sSub"))
            ss.append(_ctrl())
            e_el = _sub(ss, "e")
            for el in base:
                e_el.append(el)
            sub_el = _sub(ss, "sub")
            for el in _serialize_children(sub):
                sub_el.append(el)
            return [ss]
        if sup:
            ss = etree.Element(_m("sSup"))
            ss.append(_ctrl())
            e_el = _sub(ss, "e")
            for el in base:
                e_el.append(el)
            sup_el = _sub(ss, "sup")
            for el in _serialize_children(sup):
                sup_el.append(el)
            return [ss]
        return base
    if t == "nary":
        op = p.get("op") or "∑"
        sub = slot(1)
        sup = slot(2)
        body = slot(0)
        if p.get("operatorText"):
            name_run = _m_run(op, {"role": "function"})
            core: etree._Element = name_run
            if sub and sup:
                low = etree.Element(_m("limLow"))
                e_el = _sub(low, "e")
                e_el.append(core)
                lim = _sub(low, "lim")
                for el in _serialize_children(sub):
                    lim.append(el)
                upp = etree.Element(_m("limUpp"))
                e2 = _sub(upp, "e")
                e2.append(low)
                lim2 = _sub(upp, "lim")
                for el in _serialize_children(sup):
                    lim2.append(el)
                core = upp
            elif sub:
                low = etree.Element(_m("limLow"))
                e_el = _sub(low, "e")
                e_el.append(core)
                lim = _sub(low, "lim")
                for el in _serialize_children(sub):
                    lim.append(el)
                core = low
            elif sup:
                upp = etree.Element(_m("limUpp"))
                e_el = _sub(upp, "e")
                e_el.append(core)
                lim = _sub(upp, "lim")
                for el in _serialize_children(sup):
                    lim.append(el)
                core = upp
            func = etree.Element(_m("func"))
            func.append(_ctrl())
            fname = _sub(func, "fName")
            fname.append(core)
            e_el = _sub(func, "e")
            for el in _serialize_children(body):
                e_el.append(el)
            return [func]
        lim_loc = "undOvr" if (p.get("limits") == "abovebelow" or
                               (p.get("limits") == "auto" and not p.get("integral"))) else "subSup"
        nary = etree.Element(_m("nary"))
        npr = _sub(nary, "naryPr")
        npr.append(_val_el("chr", op))
        npr.append(_val_el("limLoc", lim_loc))
        if not sub:
            npr.append(_val_el("subHide", "1"))
        if not sup:
            npr.append(_val_el("supHide", "1"))
        npr.append(_ctrl())
        sub_el = _sub(nary, "sub")
        for el in _serialize_children(sub):
            sub_el.append(el)
        sup_el = _sub(nary, "sup")
        for el in _serialize_children(sup):
            sup_el.append(el)
        e_el = _sub(nary, "e")
        for el in _serialize_children(body):
            e_el.append(el)
        return [nary]
    if t == "fence":
        left = p.get("left", "(")
        right = p.get("right", ")")
        sep = p.get("middle", "|")
        segs = s if len(s) > 1 else [slot(0)]
        d = etree.Element(_m("d"))
        dpr = _sub(d, "dPr")
        dpr.append(_val_el("begChr", left))
        dpr.append(_val_el("sepChr", sep))
        dpr.append(_val_el("endChr", right))
        dpr.append(_val_el("grow", "1"))
        dpr.append(_ctrl())
        for seg in segs:
            d.append(_e(seg))
        return [d]
    if t == "cases":
        d = etree.Element(_m("d"))
        dpr = _sub(d, "dPr")
        dpr.append(_val_el("begChr", "{"))
        dpr.append(_val_el("endChr", ""))
        dpr.append(_val_el("grow", "1"))
        dpr.append(_ctrl())
        e = _sub(d, "e")
        arr = etree.SubElement(e, _m("eqArr"))
        arr.append(_ctrl())
        for row in s:
            arr.append(_e(row))
        return [d]
    if t == "accent":
        return [_serialize_accent(n)]
    if t == "overunder":
        return [_serialize_overunder(n)]
    if t == "arrow":
        return _serialize_arrow(n)
    if t == "box":
        return _serialize_box(n)
    if t == "strike":
        return _serialize_box(n)
    if t == "space":
        return [_m_run("\u2003", {"role": "space"})]
    if t in ("chem-formula", "chem-equation"):
        return _serialize_children(slot(0))
    if t == "phantom":
        ph = etree.Element(_m("phant"))
        ppr = _sub(ph, "phantPr")
        ppr.append(_val_el("show", "0"))
        ppr.append(_ctrl())
        e = _sub(ph, "e")
        for el in _serialize_children(slot(0)):
            e.append(el)
        return [ph]
    out: List[etree._Element] = []
    for slot_nodes in s:
        out.extend(_serialize_children(slot_nodes))
    return out


def _serialize_accent(n: Dict[str, Any]) -> etree._Element:
    kind = (n.get("props") or {}).get("kind", "hat")
    base = n.get("slots", [[]])[0] if n.get("slots") else []
    if kind in ("underdot", "undertilde", "underarrow", "underleftarrow"):
        bar = etree.Element(_m("bar"))
        bpr = _sub(bar, "barPr")
        bpr.append(_val_el("pos", "bot"))
        bpr.append(_ctrl())
        bar.append(_e(base))
        return bar
    if kind == "prime":
        ss = etree.Element(_m("sSup"))
        ss.append(_ctrl())
        ss.append(_e(base))
        sup = _sub(ss, "sup")
        sup.append(_m_run("′", {"role": "symbol"}))
        return ss
    acc = etree.Element(_m("acc"))
    accpr = _sub(acc, "accPr")
    ch = "/" if kind == "not" else _ACCENT_CHARS.get(kind, "^")
    accpr.append(_val_el("chr", ch))
    accpr.append(_ctrl())
    acc.append(_e(base))
    return acc


def _serialize_overunder(n: Dict[str, Any]) -> etree._Element:
    kind = (n.get("props") or {}).get("kind", "overline")
    slots = n.get("slots") or []
    base = slots[0] if slots else []
    label = slots[1] if len(slots) > 1 else []
    if kind in ("overline", "underline"):
        bar = etree.Element(_m("bar"))
        bpr = _sub(bar, "barPr")
        bpr.append(_val_el("pos", "top" if kind == "overline" else "bot"))
        bpr.append(_ctrl())
        bar.append(_e(base))
        return bar
    if kind in ("overbrace", "underbrace"):
        top = kind == "overbrace"
        group = etree.Element(_m("groupChr"))
        gpr = _sub(group, "groupChrPr")
        gpr.append(_val_el("chr", "⏞" if top else "⏟"))
        gpr.append(_val_el("pos", "top" if top else "bot"))
        gpr.append(_val_el("vertJc", "bot" if top else "top"))
        gpr.append(_ctrl())
        group.append(_e(base))
        if not label:
            return group
        wrap = etree.Element(_m("limUpp" if top else "limLow"))
        wrap.append(group)
        lim = _sub(wrap, "lim")
        for el in _serialize_children(label):
            lim.append(el)
        return wrap
    if kind in ("overarrow", "underarrow"):
        top = kind == "overarrow"
        group = etree.Element(_m("groupChr"))
        gpr = _sub(group, "groupChrPr")
        gpr.append(_val_el("chr", "→"))
        gpr.append(_val_el("pos", "top" if top else "bot"))
        gpr.append(_val_el("vertJc", "bot" if top else "top"))
        gpr.append(_ctrl())
        group.append(_e(base))
        return group
    if kind in ("overset", "underset", "stackrel"):
        wrap = etree.Element(_m("limUpp" if kind == "overset" else "limLow"))
        wrap.append(_e(base))
        lim = _sub(wrap, "lim")
        for el in _serialize_children(label):
            lim.append(el)
        return wrap
    bar = etree.Element(_m("bar"))
    bpr = _sub(bar, "barPr")
    bpr.append(_val_el("pos", "top"))
    bpr.append(_ctrl())
    bar.append(_e(base))
    return bar


def _serialize_arrow(n: Dict[str, Any]) -> List[etree._Element]:
    kind = (n.get("props") or {}).get("kind", "rightarrow")
    chr_ = _ARROW_CHARS.get(kind, "→")
    slots = n.get("slots") or []
    above = slots[0] if slots else []
    below = slots[1] if len(slots) > 1 else []
    core: etree._Element = _m_run(chr_, {"role": "relation"})
    if below:
        low = etree.Element(_m("limLow"))
        e_el = _sub(low, "e")
        e_el.append(core)
        lim = _sub(low, "lim")
        for el in _serialize_children(below):
            lim.append(el)
        core = low
    if above:
        upp = etree.Element(_m("limUpp"))
        e_el = _sub(upp, "e")
        e_el.append(core)
        lim = _sub(upp, "lim")
        for el in _serialize_children(above):
            lim.append(el)
        core = upp
    return [core]


def _serialize_box(n: Dict[str, Any]) -> List[etree._Element]:
    slots = n.get("slots") or []
    inner = slots[0] if slots else []
    box = etree.Element(_m("borderBox"))
    bpr = _sub(box, "borderBoxPr")
    bpr.append(_ctrl())
    e = _sub(box, "e")
    for el in _serialize_children(inner):
        e.append(el)
    return [box]


def _serialize_matrix(n: Dict[str, Any]) -> List[etree._Element]:
    p = n.get("props") or {}
    rows = n.get("rows") or []
    table = etree.Element(_m("m"))
    mpr = _sub(table, "mPr")
    col_count = max([len(r.get("cells", [])) for r in rows] + [1])
    aligns = p.get("colAligns") or [p.get("align", "c")] * col_count
    mcs = _sub(mpr, "mcs")
    start = 0
    while start < col_count:
        end = start + 1
        while end < col_count and aligns[end] == aligns[start]:
            end += 1
        mc_el = etree.SubElement(mcs, _m("mc"))
        mcpr = _sub(mc_el, "mcPr")
        mcpr.append(_val_el("count", str(end - start)))
        jc = {"l": "left", "c": "center", "r": "right"}.get(aligns[start], "center")
        mcpr.append(_val_el("mcJc", jc))
        start = end
    mpr.append(_ctrl())
    for row in rows:
        mr = _sub(table, "mr")
        for cell in row.get("cells", []):
            e = _sub(mr, "e")
            for el in _serialize_children(cell):
                e.append(el)
    if p.get("fence"):
        delims = {"paren": ("(", ")"), "bracket": ("[", "]"), "brace": ("{", "}"),
                  "bar": ("|", "|"), "norm": ("‖", "‖")}.get(p["fence"], ("(", ")"))
        d = etree.Element(_m("d"))
        dpr = _sub(d, "dPr")
        dpr.append(_val_el("begChr", delims[0]))
        dpr.append(_val_el("endChr", delims[1]))
        dpr.append(_val_el("grow", "1"))
        dpr.append(_ctrl())
        e = _sub(d, "e")
        e.append(table)
        return [d]
    return [table]


def _serialize_pile(n: Dict[str, Any]) -> List[etree._Element]:
    arr = etree.Element(_m("eqArr"))
    arr.append(_ctrl())
    for row in n.get("rows") or []:
        arr.append(_e(row))
    return [arr]


def _serialize_node(n: Optional[Dict[str, Any]]) -> List[etree._Element]:
    if not n or not isinstance(n, dict):
        return []
    t = n.get("type")
    if t == "char":
        value = str(n.get("value", ""))
        if (n.get("props") or {}).get("alignMark"):
            return [_m_run("&", {"role": "symbol"})]
        if value == " ":
            return [_m_run("\u2003", {"role": "space"})]
        return [_m_run(value, n)]
    if t == "text":
        role = "text" if n.get("role") in ("function", None) else n.get("role")
        return [_m_run(str(n.get("text", "")), {**n, "role": role})]
    if t == "space":
        width = n.get("width")
        if width == "negthin":
            return []
        count = 4 if width == "quad" else (2 if width in ("thick", "medium") else 1)
        if width == "quad":
            body = "\u2003" * 1
        else:
            body = "\u2003" * count
        return [_m_run(body, {"role": "space"})]
    if t == "template":
        return _serialize_template(n)
    if t == "matrix":
        return _serialize_matrix(n)
    if t == "pile":
        return _serialize_pile(n)
    if t == "accent":
        return [_serialize_accent(n)]
    if t == "overunder":
        return [_serialize_overunder(n)]
    if t == "fence":
        return _serialize_template({**n, "template": "fence"})
    if t == "arrow":
        return _serialize_arrow(n)
    if t in ("box", "strike"):
        return _serialize_box(n)
    if t == "chem-structure":
        return [_m_run(str((n.get("props") or {}).get("smiles", "")), {"role": "chem"})]
    if t == "orbital":
        return [_m_run(str((n.get("props") or {}).get("config", "")), {"role": "chem"})]
    if t == "lewis":
        return [_m_run(str((n.get("props") or {}).get("element", "O")), {"role": "chem"})]
    if t == "row":
        return _serialize_children(n.get("children") or [])
    if t == "math":
        return _serialize_children(n.get("children") or [])
    return []


def ast_to_omml(ast: Optional[Dict[str, Any]], *, display: Optional[bool] = None,
                kind: Optional[str] = None) -> etree._Element:
    """Build an ``m:oMath`` (or ``m:oMathPara`` when display) from an AST."""
    ast = ast or {}
    if display is None:
        if kind is not None:
            display = kind != "inline"
        elif ast.get("type") == "math":
            display = ast.get("style") != "inline"
        else:
            display = False
    if ast.get("type") == "math":
        body = _serialize_children(ast.get("children") or [])
    elif isinstance(ast, list):
        body = _serialize_children(ast)
    else:
        body = _serialize_node(ast)
    math = etree.Element(_m("oMath"))
    for el in body:
        math.append(el)
    if not display:
        return math
    para = etree.Element(_m("oMathPara"))
    ppr = _sub(para, "oMathParaPr")
    ppr.append(_val_el("jc", "centerGroup"))
    para.append(math)
    return para


def ast_to_latex(ast: Optional[Dict[str, Any]]) -> str:
    """Best-effort LaTeX source for an AST (for search, titles and fallbacks)."""
    if not ast:
        return ""

    def seq(nodes: Optional[Iterable[Dict[str, Any]]]) -> str:
        return "".join(node(n) for n in (nodes or []))

    def wrap(nodes: Optional[Iterable[Dict[str, Any]]]) -> str:
        text = seq(nodes)
        return text

    def node(n: Optional[Dict[str, Any]]) -> str:
        if not n or not isinstance(n, dict):
            return ""
        t = n.get("type")
        if t == "math":
            return seq(n.get("children"))
        if t == "row":
            return seq(n.get("children"))
        if t == "char":
            return str(n.get("value", ""))
        if t == "text":
            return "\\text{%s}" % str(n.get("text", ""))
        if t == "space":
            return "\\,"
        if t == "template":
            name = n.get("template")
            p = n.get("props") or {}
            s = n.get("slots") or []
            def slot(i: int) -> str:
                return seq(s[i]) if i < len(s) else ""
            if name == "frac":
                pattern = {"slash": "\\%s{%s}/{%s}", "beveled": "\\%s{%s}/{%s}"}.get(p.get("variant", "bar"))
                return "\\frac{%s}{%s}" % (slot(0), slot(1))
            if name == "binom":
                return "\\binom{%s}{%s}" % (slot(0), slot(1))
            if name == "root":
                if p.get("index") or len(s) > 1:
                    return "\\sqrt[%s]{%s}" % (slot(1), slot(0))
                return "\\sqrt{%s}" % slot(0)
            if name == "longdiv":
                return "\\sqrt{%s}" % slot(0)
            if name == "scripts":
                base = slot(0)
                sub = ("_{%s}" % slot(1)) if (len(s) > 1 and s[1]) else ""
                sup = ("^{%s}" % slot(2)) if (len(s) > 2 and s[2]) else ""
                if p.get("pre"):
                    return "{}%s%s{%s}" % (sub, sup, base)
                return base + sub + sup
            if name == "nary":
                op = p.get("op", "∑")
                cmd = {"∑": "\\sum", "∏": "\\prod", "∫": "\\int", "∬": "\\iint",
                       "∭": "\\iiint", "∮": "\\oint", "⋃": "\\bigcup",
                       "⋂": "\\bigcap"}.get(op, op)
                out = cmd
                if len(s) > 1 and s[1]:
                    out += "_{%s}" % slot(1)
                if len(s) > 2 and s[2]:
                    out += "^{%s}" % slot(2)
                if s and s[0]:
                    out += "{%s}" % slot(0)
                return out
            if name == "fence":
                left = p.get("left", "(")
                right = p.get("right", ")")
                middle = p.get("middle", "|")
                body = (" %s " % middle).join(seq(x) for x in s) if s else ""
                return "%s%s%s" % (left, body, right)
            if name == "cases":
                rows = " \\\\ ".join(seq(r) for r in s)
                return "\\begin{cases}%s\\end{cases}" % rows
            if name == "accent":
                cmd = {"hat": "hat", "tilde": "tilde", "dot": "dot", "ddot": "ddot",
                       "bar": "bar", "vec": "vec", "check": "check", "breve": "breve",
                       "ring": "ring", "overrightarrow": "overrightarrow",
                       "overleftarrow": "overleftarrow"}.get(p.get("kind", ""), "")
                base = seq(s[0]) if s else ""
                return ("\\%s{%s}" % (cmd, base)) if cmd else base
            if name == "overunder":
                kind = p.get("kind", "overline")
                base = seq(s[0]) if s else ""
                label = seq(s[1]) if len(s) > 1 else ""
                table = {"overline": ("\\overline", None), "underline": ("\\underline", None),
                         "overbrace": ("\\overbrace", "over"), "underbrace": ("\\underbrace", "under"),
                         "overset": ("\\overset", "over"), "underset": ("\\underset", "under"),
                         "overarrow": ("\\overrightarrow", None), "underarrow": ("\\underrightarrow", None)}
                cmd, place = table.get(kind, ("\\overline", None))
                if place == "over":
                    return "%s{%s}^{%s}" % (cmd, base, label)
                if place == "under":
                    return "%s{%s}_{%s}" % (cmd, base, label)
                return "%s{%s}" % (cmd, base)
            if name == "arrow":
                return {"rightarrow": "\\to", "leftarrow": "\\leftarrow",
                        "leftrightarrow": "\\leftrightarrow", "Rightarrow": "\\Rightarrow",
                        "Leftarrow": "\\Leftarrow", "Leftrightarrow": "\\Leftrightarrow",
                        "mapsto": "\\mapsto", "equilibrium": "\\rightleftharpoons"}.get(p.get("kind", ""), "\\to")
            if name == "box":
                return "\\boxed{%s}" % (seq(s[0]) if s else "")
            if name == "phantom":
                return "\\phantom{%s}" % (seq(s[0]) if s else "")
            if name in ("chem-formula", "chem-equation"):
                return "\\ce{%s}" % (seq(s[0]) if s else "")
            return "".join(seq(x) for x in s)
        if t == "matrix":
            rows = []
            for row in n.get("rows") or []:
                rows.append(" & ".join(seq(cell) for cell in row.get("cells", [])))
            body = " \\\\ ".join(rows)
            return "\\begin{matrix}%s\\end{matrix}" % body
        if t == "pile":
            return " \\\\ ".join(seq(r) for r in n.get("rows") or [])
        if t == "accent":
            return node({"type": "template", "template": "accent", "slots": n.get("slots", []),
                         "props": n.get("props", {})})
        if t in ("overunder", "fence", "arrow", "box", "strike"):
            return node({**n, "type": "template", "template": t})
        if t in ("chem-structure", "orbital", "lewis"):
            return str((n.get("props") or {}).get("smiles") or (n.get("props") or {}).get("config") or "")
        return ""

    text = node(ast) if ast.get("type") != "math" else seq(ast.get("children"))
    return text
