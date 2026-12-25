"""Equation numbering and cross-references for Formularly equation objects.

Word documents keep the standard field machinery: a ``SEQ`` field for the
counter, an optional ``STYLEREF`` chapter prefix, a bookmark around the number
and ``REF`` fields for cross-references.  The cached field results are kept in
sync so viewers that do not recalculate fields show the same numbers.
PowerPoint has no fields; the number is a companion text shape next to the
equation and cross-references are text runs tracked in the store.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from lxml import etree

from . import codec
from .contract import (A, P, R, W, XML, alt_text_for, clark, localname,
                       new_bookmark_name, number_bookmark_name)
from .ooxml import (Package, ensure_child_in_order, iter_visible, nearest,
                    p as p_, rq, w as w_, W_PPR_ORDER, W_RPR_ORDER,
                    word_story_parts, pptx_slide_parts)
from .payload import EquationPayload
from .store import EquationStore


@dataclass
class NumberingConfig:
    seq_name: str = "Equation"
    template: str = "({n})"
    chapter_style: Optional[str] = None
    chapter_sep: str = "-"
    restart_per_chapter: bool = True
    bookmark_prefix: str = "feqnum_"
    number_all_display: bool = False
    ref_value: str = "number"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "seq_name": self.seq_name, "template": self.template,
            "chapter_style": self.chapter_style, "chapter_sep": self.chapter_sep,
            "restart_per_chapter": self.restart_per_chapter,
            "bookmark_prefix": self.bookmark_prefix,
            "number_all_display": self.number_all_display,
            "ref_value": self.ref_value,
        }

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "NumberingConfig":
        data = data or {}
        return cls(
            seq_name=data.get("seq_name") or "Equation",
            template=data.get("template") or "({n})",
            chapter_style=data.get("chapter_style"),
            chapter_sep=data.get("chapter_sep", "-"),
            restart_per_chapter=bool(data.get("restart_per_chapter", True)),
            bookmark_prefix=data.get("bookmark_prefix") or "feqnum_",
            number_all_display=bool(data.get("number_all_display", False)),
            ref_value=data.get("ref_value") or "number",
        )


# --- field parsing -------------------------------------------------------------
@dataclass
class FieldSpan:
    kind: str                        # "complex" | "simple"
    instr: str
    begin: Optional[etree._Element] = None
    separate: Optional[etree._Element] = None
    end: Optional[etree._Element] = None
    element: Optional[etree._Element] = None
    depth: int = 0


def _own_paragraph_runs(para: etree._Element) -> List[etree._Element]:
    """Runs belonging to this paragraph (no nested text-box paragraphs)."""
    out: List[etree._Element] = []

    def walk(el: etree._Element) -> None:
        for ch in el:
            if not isinstance(ch.tag, str):
                continue
            if ch.tag == w_("p"):
                continue
            if ch.tag == w_("r"):
                out.append(ch)
            else:
                walk(ch)

    walk(para)
    return out


def iter_fields(para: etree._Element) -> List[FieldSpan]:
    spans: List[FieldSpan] = []
    stack: List[FieldSpan] = []
    for r in _own_paragraph_runs(para):
        fld = r.find(w_("fldChar"))
        if fld is not None:
            typ = fld.get(w_("fldCharType"))
            if typ == "begin":
                sp = FieldSpan(kind="complex", instr="", begin=r, depth=len(stack))
                stack.append(sp)
                spans.append(sp)
            elif typ == "separate" and stack:
                stack[-1].separate = r
            elif typ == "end" and stack:
                sp = stack.pop()
                sp.end = r
            continue
        if stack:
            instr = "".join(t.text or "" for t in r.findall(w_("instrText")))
            if instr:
                stack[-1].instr += instr
    # simple fields
    def walk_simple(el: etree._Element) -> None:
        for ch in el:
            if not isinstance(ch.tag, str):
                continue
            if ch.tag == w_("fldSimple"):
                spans.append(FieldSpan(kind="simple", instr=ch.get(w_("instr")) or "",
                                       element=ch))
            if ch.tag != w_("p"):
                walk_simple(ch)
    walk_simple(para)
    return spans


def _run(text: str) -> etree._Element:
    r = etree.Element(w_("r"))
    t = etree.SubElement(r, w_("t"))
    t.text = text
    if text[:1].isspace() or text[-1:].isspace() or not text:
        t.set(clark(XML, "space"), "preserve")
    return r


def _fld_char(typ: str) -> etree._Element:
    r = etree.Element(w_("r"))
    fc = etree.SubElement(r, w_("fldChar"))
    fc.set(w_("fldCharType"), typ)
    return r


def _instr_run(text: str) -> etree._Element:
    r = etree.Element(w_("r"))
    it = etree.SubElement(r, w_("instrText"))
    it.set(clark(XML, "space"), "preserve")
    it.text = text
    return r


def build_complex_field(instr: str, cached: str) -> List[etree._Element]:
    return [_fld_char("begin"), _instr_run(instr), _fld_char("separate"),
            _run(cached), _fld_char("end")]


def build_seq_field(seq_name: str, cached: str, switches: str = "\\* ARABIC") -> List[etree._Element]:
    return build_complex_field(f" SEQ {seq_name} {switches} ".replace("  ", " "), cached)


def build_styleref_field(style_name: str, cached: str) -> List[etree._Element]:
    return build_complex_field(f" STYLEREF {style_name} \\s ", cached)


def build_ref_field(bookmark: str, cached: str, hyperlink: bool = True) -> List[etree._Element]:
    sw = "\\h " if hyperlink else ""
    return build_complex_field(f" REF {bookmark} {sw}", cached)


def field_result_text(span: FieldSpan, para: etree._Element) -> str:
    if span.kind == "simple":
        return "".join(t.text or "" for t in span.element.iter(w_("t")))
    if span.separate is None or span.end is None:
        return ""
    children = list(para)
    try:
        i_sep = children.index(span.separate)
        i_end = children.index(span.end)
    except ValueError:
        return ""
    out = []
    for el in children[i_sep + 1:i_end]:
        out.append("".join(t.text or "" for t in el.iter(w_("t"))))
    return "".join(out)


def set_field_result(para: etree._Element, span: FieldSpan, value: str) -> bool:
    if span.kind == "simple":
        el = span.element
        for r in list(el):
            if isinstance(r.tag, str) and r.tag in (w_("r"), w_("hyperlink")):
                el.remove(r)
        el.append(_run(value))
        return True
    if span.end is None or span.end.getparent() is not para:
        return False
    children = list(para)
    try:
        i_end = children.index(span.end)
    except ValueError:
        return False
    if span.separate is not None and span.separate.getparent() is para:
        try:
            i_sep = children.index(span.separate)
        except ValueError:
            i_sep = i_end - 1
        for el in children[i_sep + 1:i_end]:
            para.remove(el)
        para.insert(list(para).index(span.end), _run(value))
        return True
    idx = list(para).index(span.end)
    para.insert(idx, _fld_char("separate"))
    para.insert(idx + 1, _run(value))
    return True


def _in_deleted(el: Optional[etree._Element]) -> bool:
    cur = el
    while cur is not None and isinstance(cur.tag, str):
        if cur.tag in (w_("del"), w_("moveFrom")):
            return True
        cur = cur.getparent()
    return False


# --- Word numbering --------------------------------------------------------------
_CHAPTER_RX = re.compile(r"^\s*(\d+(?:\.\d+)*)")


def _style_matches(style_val: Optional[str], wanted: Optional[str]) -> bool:
    if not style_val or not wanted:
        return False
    norm = lambda s: re.sub(r"\s+", "", s).lower()
    if norm(style_val) == norm(wanted):
        return True
    m = re.fullmatch(r"heading\s*(\d+)", wanted, re.I)
    if m:
        lvl = m.group(1)
        return norm(style_val) in (f"heading{lvl}", f"heading{lvl}char")
    return False


def _paragraph_style(p: etree._Element) -> Optional[str]:
    el = p.find(w_("pPr") + "/" + w_("pStyle"))
    return el.get(w_("val")) if el is not None else None


def _eq_objects_by_paragraph(objs: List[codec.OwnObject]) -> Dict[int, List[codec.OwnObject]]:
    out: Dict[int, List[codec.OwnObject]] = {}
    for o in objs:
        if o.para is None:
            continue
        out.setdefault(id(o.para), []).append(o)
    return out


def _template_parts(template: str) -> Tuple[str, str]:
    """Split ``({n})`` into literal prefix/suffix around the number."""
    if "{n}" in template:
        pre, _, suf = template.partition("{n}")
    elif "{counter}" in template:
        pre, _, suf = template.partition("{counter}")
    else:
        pre, suf = template, ""
    pre = pre.replace("{chapter}", "").replace("{counter}", "")
    suf = suf.replace("{chapter}", "").replace("{counter}", "")
    return pre, suf


def _format_display(template: str, number: str, counter: int, chapter: Optional[str]) -> str:
    try:
        return template.format(n=number, counter=counter, chapter=chapter or "")
    except Exception:  # noqa: BLE001
        return f"({number})"


def _first_number_child(p: etree._Element, anchor_unit: etree._Element) -> int:
    """Index in ``p`` after the equation anchor (append position for number runs)."""
    cur = anchor_unit
    if cur.getparent() is None:
        return len(p)
    # anchor may wrap the paragraph (block-level content control)
    node = cur
    while node is not None and node.getparent() is not p:
        node = node.getparent()
    if node is not None and node.getparent() is p:
        return list(p).index(node) + 1
    # the anchor is an ancestor of p (content control wrapping this paragraph)
    return len(p)


def _has_seq(para: etree._Element, seq_name: str) -> bool:
    pat = re.compile(r"\bSEQ\s+" + re.escape(seq_name) + r"\b", re.IGNORECASE)
    return any(pat.search(sp.instr or "") for sp in iter_fields(para))


def _seq_spans(para: etree._Element, seq_name: str) -> List[FieldSpan]:
    pat = re.compile(r"\bSEQ\s+" + re.escape(seq_name) + r"\b", re.IGNORECASE)
    return [sp for sp in iter_fields(para) if pat.search(sp.instr or "")]


def _styleref_spans(para: etree._Element) -> List[FieldSpan]:
    pat = re.compile(r"\bSTYLEREF\b", re.IGNORECASE)
    return [sp for sp in iter_fields(para) if pat.search(sp.instr or "")]


def _ref_spans(para: etree._Element) -> List[Tuple[FieldSpan, str]]:
    out = []
    rx = re.compile(r"\bREF\s+([A-Za-z_][A-Za-z0-9_]*)", re.IGNORECASE)
    for sp in iter_fields(para):
        m = rx.search(sp.instr or "")
        if m:
            out.append((sp, m.group(1)))
    return out


def _existing_number_bookmark(para: etree._Element) -> Optional[str]:
    for b in para.iter(w_("bookmarkStart")):
        name = b.get(w_("name")) or ""
        if re.match(r"^(?:feqnum_|meqnum_|eqenum_)", name):
            return name
    return None


def _bookmark_text(para: etree._Element, name: str) -> str:
    inside = False
    out: List[str] = []
    for el in para:
        if not isinstance(el.tag, str):
            continue
        if el.tag == w_("bookmarkStart") and el.get(w_("name")) == name:
            inside = True
            continue
        if el.tag == w_("bookmarkEnd") and inside:
            break
        if inside:
            out.append("".join(t.text or "" for t in el.iter(w_("t"))))
    return "".join(out)


def _insert_styleref_before_seq(p: etree._Element, config: NumberingConfig,
                                 chapter: str, seq_spans: List[FieldSpan]) -> List[FieldSpan]:
    """Insert a ``STYLEREF`` chapter field and separator ahead of the SEQ field."""
    if not seq_spans:
        return []
    anchor = seq_spans[0].begin
    if anchor is None or anchor.getparent() is not p:
        return []
    idx = list(p).index(anchor)
    if idx > 0:
        prev = p[idx - 1]
        if isinstance(prev.tag, str) and prev.tag == w_("bookmarkStart"):
            idx -= 1
    runs = build_styleref_field(config.chapter_style or "Heading1", chapter)
    runs.append(_run(config.chapter_sep))
    for r in runs:
        p.insert(idx, r)
        idx += 1
    return _styleref_spans(p)


def _ensure_bookmark_covers(p: etree._Element, name: str,
                            styleref_spans: List[FieldSpan],
                            seq_spans: List[FieldSpan]) -> bool:
    """Make the number bookmark wrap chapter prefix and counter fields."""
    children = list(p)
    idxs: List[int] = []
    for sp in list(styleref_spans) + list(seq_spans):
        for el in (sp.begin, sp.end):
            if el is not None and el.getparent() is p and el in children:
                idxs.append(children.index(el))
    if not idxs:
        return False
    start, end = min(idxs), max(idxs)
    bs = next((b for b in p.iter(w_("bookmarkStart")) if b.get(w_("name")) == name), None)
    be = None
    if bs is not None:
        bid = bs.get(w_("id"))
        be = next((b for b in p.iter(w_("bookmarkEnd")) if b.get(w_("id")) == bid), None)
        if bs in children and children.index(bs) < start and be is not None and be in children \
                and children.index(be) > end:
            return False
        p.remove(bs)
        if be is not None and be.getparent() is p:
            p.remove(be)
    root = p
    while root.getparent() is not None:
        root = root.getparent()
    bid = str(codec.next_bookmark_id(root))
    bs_new = etree.Element(w_("bookmarkStart"))
    bs_new.set(w_("id"), bid)
    bs_new.set(w_("name"), name)
    be_new = etree.Element(w_("bookmarkEnd"))
    be_new.set(w_("id"), bid)
    p.insert(start, bs_new)
    p.insert(end + 2, be_new)
    return True


def _wrap_number_bookmark(p: etree._Element, name: str, seq_spans: List[FieldSpan],
                          styleref_spans: List[FieldSpan]) -> bool:
    if any(b.get(w_("name")) == name for b in p.iter(w_("bookmarkStart"))):
        return False
    children = list(p)
    idxs: List[int] = []
    for sp in list(seq_spans) + list(styleref_spans):
        for el in (sp.begin, sp.end):
            if el is not None and el.getparent() is p and el in children:
                idxs.append(children.index(el))
    if not idxs:
        return False
    start, end = min(idxs), max(idxs)
    root = p
    while root.getparent() is not None:
        root = root.getparent()
    bid = str(codec.next_bookmark_id(root))
    bs = etree.Element(w_("bookmarkStart"))
    bs.set(w_("id"), bid)
    bs.set(w_("name"), name)
    be = etree.Element(w_("bookmarkEnd"))
    be.set(w_("id"), bid)
    p.insert(start, bs)
    p.insert(end + 2, be)
    return True


def _append_number_runs(p: etree._Element, anchor_unit: etree._Element,
                        config: NumberingConfig, cached: str,
                        chapter: Optional[str], bookmark: Optional[str],
                        root: etree._Element) -> Tuple[Optional[str], bool]:
    pre, suf = _template_parts(config.template)
    insert_at = _first_number_child(p, anchor_unit)
    runs: List[etree._Element] = []
    if not any(isinstance(c.tag, str) and c.tag == w_("tab") for c in p):
        tab_run = etree.Element(w_("r"))
        etree.SubElement(tab_run, w_("tab"))
        runs.append(tab_run)
    if pre:
        runs.append(_run(pre))
    use_bm = bookmark or number_bookmark_name("eq_" + "placeholder", prefix=config.bookmark_prefix)
    bs = None
    be = None
    bm_id = None
    created = False
    seq_runs: List[etree._Element] = []
    if chapter and config.chapter_style:
        seq_runs.extend(build_styleref_field(config.chapter_style, chapter))
        seq_runs.append(_run(config.chapter_sep))
    seq_runs.extend(build_seq_field(config.seq_name, cached))
    for r in runs:
        p.insert(insert_at, r)
        insert_at += 1
    if use_bm:
        bm_id = str(codec.next_bookmark_id(root))
        bs = etree.Element(w_("bookmarkStart"))
        bs.set(w_("id"), bm_id)
        bs.set(w_("name"), use_bm)
        p.insert(insert_at, bs)
        insert_at += 1
        created = True
    for r in seq_runs:
        p.insert(insert_at, r)
        insert_at += 1
    if be is not None or (use_bm and created):
        be = etree.Element(w_("bookmarkEnd"))
        be.set(w_("id"), bm_id)
        p.insert(insert_at, be)
        insert_at += 1
    if suf:
        p.insert(insert_at, _run(suf))
    return (use_bm if created else None), created


def renumber_docx(pkg: Package, config: Optional[NumberingConfig] = None, *,
                  store: Optional[EquationStore] = None,
                  save: bool = True) -> Dict[str, Any]:
    """Refresh equation numbers, bookmarks and REF cross-references in a .docx."""
    store_part = EquationStore.find(pkg)
    store = store or (EquationStore(pkg, store_part) if store_part else None)
    if config is None:
        cfg = (store.config.get("numbering") if store is not None else None) or {}
        config = NumberingConfig.from_dict(cfg)
    objects = [o for o in codec.scan_docx(pkg, store=store) if o.anchor != "orphan"]
    by_para = _eq_objects_by_paragraph(objects)
    counter = 0
    chapter: Optional[str] = None
    numbers: List[Dict[str, Any]] = []
    bookmark_values: Dict[str, str] = {}
    changed = False
    created_store = False
    for part in word_story_parts(pkg):
        if not pkg.has(part):
            continue
        root = pkg.root(part)
        paras = [el for el in iter_visible(root) if isinstance(el.tag, str) and el.tag == w_("p")]
        for p in paras:
            if _in_deleted(p):
                continue
            if config.chapter_style:
                style_val = _paragraph_style(p)
                if _style_matches(style_val, config.chapter_style):
                    text = "".join(t.text or "" for t in p.iter(w_("t")))
                    mch = _CHAPTER_RX.match(text)
                    if mch:
                        chapter = mch.group(1)
                        if config.restart_per_chapter:
                            counter = 0
            here = by_para.get(id(p), [])
            for obj in here:
                if obj.kind != "display":
                    continue
                rec = store.get(obj.id) if (store is not None and obj.id) else None
                pay = obj.payload if obj.has_payload else rec
                had_seq = _has_seq(p, config.seq_name)
                record_numbered = bool(pay and pay.numbering and pay.numbering.get("enabled"))
                numbered = had_seq or record_numbered or config.number_all_display
                if not numbered:
                    continue
                if obj.legacy and not had_seq and not record_numbered and not config.number_all_display:
                    continue
                counter += 1
                number_str = f"{chapter}{config.chapter_sep}{counter}" if chapter else str(counter)
                display = _format_display(config.template, number_str, counter, chapter)
                seq_spans = _seq_spans(p, config.seq_name)
                for sp in seq_spans:
                    set_field_result(p, sp, str(counter))
                    changed = True
                bm_name = None
                if pay and pay.numbering:
                    bm_name = pay.numbering.get("bookmark")
                if not bm_name:
                    bm_name = _existing_number_bookmark(p)
                if not bm_name and obj.id and not obj.legacy:
                    bm_name = number_bookmark_name(obj.id, prefix=config.bookmark_prefix)
                if not obj.legacy:
                    # add missing number fields/bookmark when numbering is wanted
                    if not seq_spans and obj.kind == "display" and (
                            config.number_all_display or record_numbered):
                        new_bm, _created = _append_number_runs(
                            p, obj.unit, config, str(counter), chapter,
                            bm_name, root)
                        changed = True
                        bm_name = bm_name or new_bm
                        seq_spans = _seq_spans(p, config.seq_name)
                if config.chapter_style and chapter and seq_spans:
                    sr = _styleref_spans(p)
                    if not sr:
                        sr = _insert_styleref_before_seq(p, config, chapter, seq_spans)
                        changed = True
                    for sp in sr:
                        if field_result_text(sp, p) != chapter:
                            set_field_result(p, sp, chapter)
                            changed = True
                    if not obj.legacy and bm_name:
                        if _ensure_bookmark_covers(p, bm_name, sr, seq_spans):
                            changed = True
                if bm_name and not obj.legacy and seq_spans:
                    if _ensure_bookmark_covers(p, bm_name, _styleref_spans(p), seq_spans):
                        changed = True
                if not bm_name:
                    bm_name = _existing_number_bookmark(p)
                ref_value = display if config.ref_value == "display" else number_str
                if bm_name:
                    bookmark_values[bm_name] = ref_value
                if obj.id and not obj.legacy and store is not None:
                    base = rec or obj.payload
                    updated = base.clone()
                    updated.kind = obj.kind
                    updated.numbering = {
                        "enabled": True, "seq": config.seq_name, "value": counter,
                        "chapter": chapter, "number": number_str, "display": display,
                        "bookmark": bm_name,
                    }
                    updated = updated.bump(source=updated.source or "editor")
                    codec.sync_payload(pkg, obj, updated, store, save_store=False)
                    obj.payload = updated
                    changed = True
                numbers.append({
                    "id": obj.id, "part": part, "value": counter, "chapter": chapter,
                    "number": number_str, "display": display, "bookmark": bm_name,
                })
        pkg.touch(part)
    # cross references
    refs_updated = 0
    stale: List[Dict[str, str]] = []
    for part in word_story_parts(pkg):
        if not pkg.has(part):
            continue
        root = pkg.root(part)
        for p in root.iter(w_("p")):
            if _in_deleted(p):
                continue
            for sp, bm in _ref_spans(p):
                if bm in bookmark_values:
                    if field_result_text(sp, p) != bookmark_values[bm]:
                        set_field_result(p, sp, bookmark_values[bm])
                        changed = True
                    refs_updated += 1
                else:
                    stale.append({"part": part, "bookmark": bm})
    if store is not None:
        store.config["numbering"] = config.to_dict()
        if changed or store.dirty:
            store.save()
    return {"numbers": numbers, "refs_updated": refs_updated,
            "stale_refs": stale, "changed": changed}


# --- Word cross references --------------------------------------------------------
def find_number_bookmark(pkg: Package, eq_id: str,
                         prefixes: Iterable[str] = ("feqnum_", "meqnum_", "eqenum_")) -> Optional[str]:
    core = eq_id[3:] if eq_id.startswith("eq_") else eq_id
    wanted = {"eq_" + core}
    for pref in prefixes:
        wanted.add(pref + core)
    for part in word_story_parts(pkg):
        if not pkg.has(part):
            continue
        root = pkg.root(part)
        for b in root.iter(w_("bookmarkStart")):
            name = b.get(w_("name")) or ""
            for pref in prefixes:
                if name == pref + core:
                    return name
    return None


def add_cross_reference(pkg: Package, part: str, para: etree._Element, eq_id: str, *,
                        prefix: str = "Eq. (", suffix: str = ")",
                        hyperlink: bool = True,
                        store: Optional[EquationStore] = None) -> Dict[str, Any]:
    bm = find_number_bookmark(pkg, eq_id)
    cached = "?"
    if bm:
        root = pkg.root(part) if pkg.has(part) else None
        cached = None
        for part2 in word_story_parts(pkg):
            if not pkg.has(part2):
                continue
            for p in pkg.root(part2).iter(w_("p")):
                text = _bookmark_text(p, bm)
                if text:
                    cached = text
                    break
            if cached:
                break
        cached = cached or "?"
    if bm is None:
        # fall back to the stored numbering record
        sp = EquationStore.find(pkg)
        st = store or (EquationStore(pkg, sp) if sp else None)
        rec = st.get(eq_id) if st is not None else None
        if rec and rec.numbering:
            cached = str(rec.numbering.get("display") or rec.numbering.get("number") or "?")
            return _insert_ref_runs(para, None, cached, prefix, suffix, hyperlink)
        return {"inserted": False, "reason": "no_number_bookmark", "id": eq_id}
    return _insert_ref_runs(para, bm, cached, prefix, suffix, hyperlink)


def _insert_ref_runs(para: etree._Element, bookmark: Optional[str], cached: str,
                     prefix: str, suffix: str, hyperlink: bool) -> Dict[str, Any]:
    runs: List[etree._Element] = []
    if prefix:
        runs.append(_run(prefix))
    if bookmark:
        runs.extend(build_ref_field(bookmark, cached, hyperlink=hyperlink))
    else:
        runs.append(_run(cached))
    if suffix:
        runs.append(_run(suffix))
    for r in runs:
        para.append(r)
    return {"inserted": True, "bookmark": bookmark, "cached": cached,
            "runs_added": len(runs)}


# --- PowerPoint numbering ---------------------------------------------------------
def _slide_size(pkg: Package) -> Tuple[int, int]:
    if pkg.has("ppt/presentation.xml"):
        root = pkg.root("ppt/presentation.xml")
        sz = root.find(p_("sldSz"))
        if sz is not None:
            try:
                return int(sz.get("cx", "12192000")), int(sz.get("cy", "6858000"))
            except ValueError:
                pass
    return 12192000, 6858000


def _companion_name(eq_id: str) -> str:
    core = eq_id[3:] if eq_id.startswith("eq_") else eq_id
    return f"feqnum_{core}"


def _find_companion(sp_tree: etree._Element, eq_id: str) -> Optional[etree._Element]:
    name = _companion_name(eq_id)
    for sp in sp_tree.iter(p_("sp")):
        cnv = codec.cnvpr_of(sp)
        if cnv is not None and cnv.get("name") == name:
            return sp
    return None


def _companion_shape(shape_id: int, eq_id: str, text: str,
                     x: int, y: int, cx: int, cy: int) -> etree._Element:
    from .contract import A as A_NS
    sp = etree.Element(p_("sp"))
    nv = etree.SubElement(sp, p_("nvSpPr"))
    cnv = etree.SubElement(nv, p_("cNvPr"))
    cnv.set("id", str(int(shape_id)))
    cnv.set("name", _companion_name(eq_id))
    cnv.set("descr", f"Equation number for {eq_id}")
    cns = etree.SubElement(nv, p_("cNvSpPr"))
    cns.set("txBox", "1")
    etree.SubElement(nv, p_("nvPr"))
    sppr = etree.SubElement(sp, p_("spPr"))
    xfrm = etree.SubElement(sppr, clark(A_NS, "xfrm"))
    off = etree.SubElement(xfrm, clark(A_NS, "off"))
    off.set("x", str(int(x)))
    off.set("y", str(int(y)))
    ext = etree.SubElement(xfrm, clark(A_NS, "ext"))
    ext.set("cx", str(int(cx)))
    ext.set("cy", str(int(cy)))
    geom = etree.SubElement(sppr, clark(A_NS, "prstGeom"))
    geom.set("prst", "rect")
    etree.SubElement(geom, clark(A_NS, "avLst"))
    etree.SubElement(sppr, clark(A_NS, "noFill"))
    tx = etree.SubElement(sp, p_("txBody"))
    bodypr = etree.SubElement(tx, clark(A_NS, "bodyPr"))
    bodypr.set("wrap", "none")
    bodypr.set("anchor", "ctr")
    for k in ("lIns", "tIns", "rIns", "bIns"):
        bodypr.set(k, "0")
    etree.SubElement(tx, clark(A_NS, "lstStyle"))
    para = etree.SubElement(tx, clark(A_NS, "p"))
    ppr = etree.SubElement(para, clark(A_NS, "pPr"))
    ppr.set("algn", "l")
    run = etree.SubElement(para, clark(A_NS, "r"))
    rpr = etree.SubElement(run, clark(A_NS, "rPr"))
    rpr.set("lang", "en-US")
    t = etree.SubElement(run, clark(A_NS, "t"))
    t.text = text
    return sp


def _set_shape_text(sp: etree._Element, text: str) -> bool:
    for t_el in sp.iter():
        if isinstance(t_el.tag, str) and localname(t_el.tag) == "t":
            if t_el.text != text:
                t_el.text = text
                return True
            return False
    return False


def renumber_pptx(pkg: Package, config: Optional[NumberingConfig] = None, *,
                  store: Optional[EquationStore] = None,
                  save: bool = True) -> Dict[str, Any]:
    store_part = EquationStore.find(pkg)
    store = store or (EquationStore(pkg, store_part) if store_part else None)
    if config is None:
        cfg = (store.config.get("numbering") if store is not None else None) or {}
        config = NumberingConfig.from_dict(cfg)
    objects = [o for o in codec.scan_pptx(pkg, store=store) if o.anchor != "orphan"]
    slide_order = {part: i for i, part in enumerate(pptx_slide_parts(pkg))}
    objects.sort(key=lambda o: (slide_order.get(o.part, 10 ** 6), _shape_index(o)))
    slide_w, _slide_h = _slide_size(pkg)
    counter = 0
    numbers: List[Dict[str, Any]] = []
    changed = False
    for obj in objects:
        if obj.legacy or obj.kind != "display":
            continue
        rec = store.get(obj.id) if (store is not None and obj.id) else None
        pay = obj.payload if obj.has_payload else rec
        numbered = config.number_all_display or bool(pay and pay.numbering and pay.numbering.get("enabled"))
        if not numbered or obj.shape is None or obj.part not in pkg.names():
            continue
        counter += 1
        number_str = str(counter)
        display = _format_display(config.template, number_str, counter, None)
        root = pkg.root(obj.part)
        sp_tree = root.find(".//" + p_("spTree"))
        if sp_tree is None:
            continue
        xfrm = obj.xfrm or {"x": 914400, "y": 914400, "cx": 914400, "cy": 457200}
        companion = _find_companion(sp_tree, obj.id or "")
        if companion is None:
            shape_id = codec.next_shape_id(root)
            cx = max(457200, int(120000 * max(2, len(display)) + 91440))
            x = int(xfrm["x"] + xfrm["cx"] + 91440)
            x = min(x, max(0, slide_w - cx - 91440))
            companion = _companion_shape(shape_id, obj.id or "", display,
                                         x, int(xfrm["y"]), cx, int(xfrm["cy"]))
            # insert directly after the equation shape
            idx = list(sp_tree).index(obj.shape) + 1 if obj.shape in list(sp_tree) else len(sp_tree)
            sp_tree.insert(idx, companion)
            changed = True
        else:
            if _set_shape_text(companion, display):
                changed = True
        bm = _companion_name(obj.id or "")
        if obj.id and store is not None:
            base = rec or obj.payload
            updated = base.clone()
            updated.kind = "display"
            updated.numbering = {
                "enabled": True, "seq": config.seq_name, "value": counter,
                "chapter": None, "number": number_str, "display": display,
                "bookmark": bm, "shape": bm,
            }
            updated = updated.bump(source=updated.source or "editor")
            codec.sync_payload(pkg, obj, updated, store, save_store=False)
            obj.payload = updated
            changed = True
        numbers.append({"id": obj.id, "part": obj.part, "value": counter,
                        "number": number_str, "display": display, "shape": bm})
        pkg.touch(obj.part)
    # static cross references recorded in the store
    refs_updated = 0
    by_id = {n["id"]: n for n in numbers if n.get("id")}
    if store is not None:
        for ref in store.config.get("pptx_refs", []) or []:
            target = by_id.get(ref.get("eq_id"))
            part = ref.get("part")
            if not target or not part or not pkg.has(part):
                continue
            root = pkg.root(part)
            for sp in root.iter(p_("sp")):
                cnv = codec.cnvpr_of(sp)
                if cnv is not None and cnv.get("id") == ref.get("shape_id"):
                    tx = sp.find(p_("txBody"))
                    if tx is None:
                        break
                    paras = tx.findall(clark(A, "p"))
                    pi = ref.get("p_index", 0)
                    if 0 <= pi < len(paras):
                        runs = paras[pi].findall(clark(A, "r"))
                        ri = ref.get("run_index", 0)
                        if 0 <= ri < len(runs):
                            for t in runs[ri].iter():
                                if isinstance(t.tag, str) and localname(t.tag) == "t":
                                    val = f"{ref.get('prefix', '')}{target['display']}{ref.get('suffix', '')}"
                                    if t.text != val:
                                        t.text = val
                                        changed = True
                                    refs_updated += 1
                                    break
                    break
        store.config["numbering"] = config.to_dict()
        if changed or store.dirty:
            store.save()
    return {"numbers": numbers, "refs_updated": refs_updated, "changed": changed}


def _shape_index(obj: codec.OwnObject) -> int:
    if obj.shape is None or obj.shape.getparent() is None:
        return 0
    try:
        return list(obj.shape.getparent()).index(obj.shape)
    except ValueError:
        return 0


def add_pptx_cross_reference(pkg: Package, slide_part: str, para: etree._Element,
                             eq_id: str, *, prefix: str = "Eq. (",
                             suffix: str = ")", display: Optional[str] = None,
                             store: Optional[EquationStore] = None) -> Dict[str, Any]:
    store_part = EquationStore.find(pkg)
    store = store or (EquationStore(pkg, store_part) if store_part else None)
    if display is None:
        display = "?"
        rec = store.get(eq_id) if store is not None else None
        if rec and rec.numbering:
            display = str(rec.numbering.get("display") or rec.numbering.get("number") or "?")
    from .contract import A as A_NS
    run = etree.SubElement(para, clark(A_NS, "r"))
    t = etree.SubElement(run, clark(A_NS, "t"))
    t.text = f"{prefix}{display}{suffix}"
    shape = None
    cur = para
    while cur is not None:
        if isinstance(cur.tag, str) and localname(cur.tag) in ("sp", "graphicFrame", "pic"):
            shape = cur
            break
        cur = cur.getparent()
    shape_id = None
    p_index = 0
    run_index = 0
    if shape is not None:
        cnv = codec.cnvpr_of(shape)
        shape_id = cnv.get("id") if cnv is not None else None
        tx = shape.find(p_("txBody"))
        if tx is not None:
            paras = tx.findall(clark(A, "p"))
            p_index = paras.index(para) if para in paras else 0
            run_index = len(para.findall(clark(A, "r"))) - 1
    if store is not None:
        refs = store.config.setdefault("pptx_refs", [])
        refs.append({"part": slide_part, "shape_id": shape_id, "p_index": p_index,
                     "run_index": run_index, "eq_id": eq_id, "prefix": prefix,
                     "suffix": suffix})
        store.save()
    return {"inserted": True, "display": display, "shape_id": shape_id,
            "p_index": p_index, "run_index": run_index}
