"""Small lxml helpers shared by all eqbridge modules."""
from __future__ import annotations

import copy
import hashlib
from typing import Iterable, Optional

from lxml import etree

from .namespaces import (
    A, A14, ASVG, CT, M, MC, MEQ, P, PIC, PR, R, W, WP, XML,
)

PARSER = etree.XMLParser(
    remove_blank_text=False,
    resolve_entities=False,
    huge_tree=True,
    strip_cdata=False,
    remove_comments=False,
)


def qn(clark: str) -> str:
    """Validate/return a Clark-notation name."""
    if not clark.startswith("{"):
        raise ValueError(f"expected Clark notation, got {clark!r}")
    return clark


def clark(ns: str, local: str) -> str:
    return "{%s}%s" % (ns, local)


def localname(tag: str) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def namespace(tag: str) -> str:
    if isinstance(tag, str) and tag.startswith("{"):
        return tag[1:].split("}", 1)[0]
    return ""


def parse_xml(data: bytes, *, preserve_ws: bool = True) -> etree._Element:
    return etree.fromstring(data, parser=PARSER)


def serialize(root: etree._Element, *, pretty: bool = False) -> bytes:
    """Serialize an OOXML part with the standard XML declaration."""
    if pretty:
        data = etree.tostring(root, pretty_print=True, xml_declaration=True,
                              encoding="UTF-8", standalone=True)
    else:
        data = etree.tostring(root, pretty_print=False, xml_declaration=True,
                              encoding="UTF-8", standalone=True)
    return data


def new_element(tag: str, nsmap: Optional[dict] = None, **attrs) -> etree._Element:
    el = etree.Element(tag, nsmap=nsmap) if nsmap else etree.Element(tag)
    for k, v in attrs.items():
        if v is None:
            continue
        if k.startswith("{"):
            el.set(k, str(v))
        else:
            el.set(k, str(v))
    return el


def sub(parent: etree._Element, tag: str, nsmap: Optional[dict] = None):
    return etree.SubElement(parent, tag, nsmap=nsmap) if nsmap else etree.SubElement(parent, tag)


def w_attr(name: str) -> str:
    return clark(W, name)


def r_attr(name: str) -> str:
    return clark(R, name)


def xml_space_preserve(el: etree._Element) -> None:
    el.set(clark(XML, "space"), "preserve")


# ---------------------------------------------------------------------------
# Child ordering (ECMA-376 sequences such as w:rPr / w:pPr / w:sdtPr ...)
# ---------------------------------------------------------------------------

W_RPR_ORDER = [
    "rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike",
    "dstrike", "outline", "shadow", "emboss", "imprint", "noProof",
    "snapToGrid", "vanish", "webHidden", "color", "spacing", "w", "kern",
    "position", "sz", "szCs", "highlight", "u", "effect", "bdr", "shd",
    "fitText", "vertAlign", "rtl", "cs", "em", "lang", "eastAsianLayout",
    "specVanish", "oMath",
]

W_PPR_ORDER = [
    "pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr",
    "widowControl", "numPr", "suppressLineNumbers", "pBdr", "shd", "tabs",
    "suppressAutoHyphens", "kinsoku", "wordWrap", "overflowPunct",
    "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd",
    "snapToGrid", "spacing", "ind", "contextualSpacing", "mirrorIndents",
    "suppressOverlap", "jc", "textDirection", "textAlignment",
    "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr", "sectPr",
    "pPrChange",
]

W_SDTPr_ORDER = [
    "rPr", "alias", "tag", "id", "lock", "placeholder", "temporary",
    "showingPlcHdr", "dataBinding", "label", "tabIndex",
]


def ensure_child_in_order(parent: etree._Element, tag: str, order: list[str],
                          *, replace: bool = True) -> etree._Element:
    """Return parent's child ``tag``, creating it in schema order if missing."""
    existing = parent.find(tag)
    if existing is not None:
        if not replace:
            return existing
        # keep the existing element (callers usually overwrite its attrs/children)
        return existing
    name = localname(tag)
    el = etree.Element(tag)
    try:
        idx = order.index(name)
    except ValueError:
        parent.append(el)
        return el
    later = set(order[idx + 1:])
    for i, child in enumerate(parent):
        if localname(child.tag) in later:
            parent.insert(i, el)
            return el
    parent.append(el)
    return el


def remove_children(parent: etree._Element, tag: str) -> None:
    for el in list(parent.findall(tag)):
        parent.remove(el)


# ---------------------------------------------------------------------------
# MCE-aware traversal
# ---------------------------------------------------------------------------

def _requires_ok(requires: str, nsmap: dict) -> bool:
    """True if every prefix in ``Requires`` is understood by eqbridge.

    We treat a prefix as understood when it is bound in scope and is a known
    Office extension prefix.  Unknown extensions fall back to mc:Fallback,
    which is exactly the MCE rule and prevents double-counting text boxes
    (DrawingML choice + VML fallback) and PowerPoint equations.
    """
    if not requires:
        return True
    for prefix in requires.split():
        if prefix not in nsmap:
            return False
        if prefix not in _UNDERSTOOD:
            return False
    return True


_UNDERSTOOD = {
    "a14", "wp14", "w14", "w15", "w16", "w16se", "w16cid", "w16cex",
    "w16sdtdh", "w16du", "p14", "p15", "p16", "asvg", "wps", "wpg",
    "m", "w", "a", "p", "r", "wp", "pic", "mc",
}


def iter_mce_children(elem: etree._Element) -> Iterable[etree._Element]:
    """Yield the effective children of ``elem`` after MCE processing."""
    for child in elem:
        if not isinstance(child.tag, str):
            continue  # comments / PIs
        if child.tag == clark(MC, "AlternateContent"):
            chosen = None
            for choice in child.findall(clark(MC, "Choice")):
                req = choice.get("Requires", "")
                if _requires_ok(req, choice.nsmap):
                    chosen = choice
                    break
            if chosen is None:
                chosen = child.find(clark(MC, "Fallback"))
            if chosen is not None:
                yield from iter_mce_children(chosen)
        else:
            yield child


def iter_mce_descendants(elem: etree._Element) -> Iterable[etree._Element]:
    """Document-order descendants of ``elem`` following MCE choice/fallback."""
    for child in iter_mce_children(elem):
        yield child
        yield from iter_mce_descendants(child)


# ---------------------------------------------------------------------------
# Namespace declaration surgery on existing roots (lxml cannot set xmlns:*)
# ---------------------------------------------------------------------------

def rebuild_root_with_nsmap(root: etree._Element, extra: dict) -> etree._Element:
    """Return a copy of ``root`` with ``extra`` prefixes added to its nsmap.

    lxml refuses to modify nsmap in place, so the root element is recreated
    (attributes/text/children preserved) and the old root's children moved.
    """
    nsmap = dict(root.nsmap)
    changed = False
    for prefix, uri in extra.items():
        if prefix not in nsmap:
            nsmap[prefix] = uri
            changed = True
    if not changed:
        return root
    new_root = etree.Element(root.tag, nsmap=nsmap)
    for k, v in root.attrib.items():
        new_root.set(k, v)
    new_root.text = root.text
    new_root.tail = root.tail
    # preserve comments/PIs that precede children
    for child in list(root):
        new_root.append(child)
    return new_root


def ensure_ns(part, prefix: str, uri: str) -> None:
    """Ensure ``prefix -> uri`` is declared on the root element of ``part``."""
    root = part.root
    if root.nsmap.get(prefix) == uri:
        return
    new_root = rebuild_root_with_nsmap(root, {prefix: uri})
    if new_root is not root:
        part.replace_root(new_root)


def add_ignorable(part, prefix: str, uri: str) -> None:
    """Ensure prefix is declared and listed in mc:Ignorable on the root."""
    ensure_ns(part, prefix, uri)
    ensure_ns(part, "mc", MC)
    root = part.root
    ign = root.get(clark(MC, "Ignorable"), "")
    tokens = ign.split()
    if prefix not in tokens:
        tokens.append(prefix)
        root.set(clark(MC, "Ignorable"), " ".join(tokens))


# ---------------------------------------------------------------------------
# Misc
# ---------------------------------------------------------------------------

def canonical_hash(elem: etree._Element) -> str:
    data = etree.tostring(elem, xml_declaration=False, encoding="UTF-8")
    return hashlib.sha256(data).hexdigest()


def deep_copy(elem: etree._Element) -> etree._Element:
    return copy.deepcopy(elem)


def twips_to_emu(twips: int) -> int:
    return int(round(twips * 635))  # 1 twip = 635 EMU


def emu_to_twips(emu: int) -> int:
    return int(round(emu / 635))
