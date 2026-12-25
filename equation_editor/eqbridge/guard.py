"""Drop-in hardening adapter for ``equation_editor.eqbridge``.

Usage inside the application::

    from integration import eqbridge_guard
    eqbridge_guard.install()          # optional limits=IntakeLimits(...)
    ...
    eqbridge_guard.uninstall()        # restore the original functions in tests

``install`` replaces ``opc.Package.load``/``load_bytes`` with the bounded ZIP
reader, replaces ``xmlutil.parse_xml``/``opc.parse_xml`` with the entity-free
parser gate, and leaves the rest of eqbridge untouched.  The helper functions
below can be used directly without patching anything.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

try:  # allow importing from the local directory or from the repository root
    from equation_editor import eqguard
except ImportError:  # pragma: no cover
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from equation_editor import eqguard

from equation_editor.eqguard.canonical import PayloadVerdict, classify_bytes, parse_json_payload
from equation_editor.eqguard.errors import PayloadError, XMLSecurityError
from equation_editor.eqguard.limits import IntakeLimits, XMLLimits, DEFAULT_LIMITS
from equation_editor.eqguard.scan import decode_customxml_records
from equation_editor.eqguard.xmlsafe import check_xml
from equation_editor.eqguard.ziputil import (
    BoundedPackage, bounded_package_from_parts, open_package, safe_extract,
    validate_part_name,
)

_ORIGINALS: Dict[str, Any] = {}
_LIMITS: IntakeLimits = DEFAULT_LIMITS


def _load_eqbridge(repo_root: Any = None):
    if repo_root is not None:
        root = str(Path(repo_root).resolve())
        if root not in sys.path:
            sys.path.insert(0, root)
    from equation_editor.eqbridge import opc, xmlutil  # type: ignore
    return opc, xmlutil


def _make_lxml_parser():
    from lxml import etree
    return etree.XMLParser(
        remove_blank_text=False, resolve_entities=False, no_network=True,
        load_dtd=False, huge_tree=False, strip_cdata=False, remove_comments=False,
    )


def guarded_parse_xml(data: bytes, preserve_ws: bool = True, *,
                      limits: Optional[XMLLimits] = None):
    """Validate with expat bounds, then parse with a no-network lxml parser."""
    check_xml(data, limits or _LIMITS.xml)
    from lxml import etree
    return etree.fromstring(data, parser=_make_lxml_parser())


def _guarded_json_loads(text: str):
    """Strict JSON decode used by the eqbridge customXml store."""
    try:
        return parse_json_payload(text, _LIMITS.payload)
    except PayloadError:
        return {}


def _adopt(package_obj: Any, bounded: BoundedPackage) -> None:
    package_obj._parts = {name: bounded.read(name) for name in bounded.names()}
    package_obj._order = list(bounded.names())
    package_obj._roots = {}
    package_obj.guard_stats = bounded.stats


def _guarded_load_bytes(self, data: bytes, limits: Optional[IntakeLimits] = None):
    bounded = open_package(data, (limits or _LIMITS).archive)
    _adopt(self, bounded)
    return self


def _guarded_load(self, path: str, limits: Optional[IntakeLimits] = None):
    bounded = open_package(path, (limits or _LIMITS).archive)
    _adopt(self, bounded)
    return self


def install(limits: Optional[IntakeLimits] = None, repo_root: Any = None, *,
            patch_package: bool = True, patch_xml: bool = True) -> Dict[str, Any]:
    """Patch eqbridge entry points; returns the list of patched attributes."""
    global _LIMITS
    opc, xmlutil = _load_eqbridge(repo_root)
    _LIMITS = limits or DEFAULT_LIMITS
    patched: List[str] = []
    if patch_package:
        if "opc.Package.load_bytes" not in _ORIGINALS:
            _ORIGINALS["opc.Package.load_bytes"] = (opc.Package, "load_bytes",
                                                    opc.Package.load_bytes)
            _ORIGINALS["opc.Package.load"] = (opc.Package, "load", opc.Package.load)
        opc.Package.load_bytes = _guarded_load_bytes
        opc.Package.load = _guarded_load
        patched += ["opc.Package.load_bytes", "opc.Package.load"]
    if patch_xml:
        try:
            from equation_editor.eqbridge import customxml as _customxml  # type: ignore
        except Exception:  # noqa: BLE001
            _customxml = None
        if _customxml is not None and "customxml._loads" not in _ORIGINALS:
            _ORIGINALS["customxml._loads"] = (_customxml, "_loads", _customxml._loads)
            _customxml._loads = _guarded_json_loads
            patched.append("customxml._loads")
        original = xmlutil.parse_xml
        if "xmlutil.parse_xml" not in _ORIGINALS:
            _ORIGINALS["xmlutil.parse_xml"] = (xmlutil, "parse_xml", original)
        xmlutil.parse_xml = guarded_parse_xml
        patched.append("xmlutil.parse_xml")
        for mod_name, mod in list(sys.modules.items()):
            if not mod_name.startswith("equation_editor.eqbridge") or mod is None:
                continue
            if getattr(mod, "parse_xml", None) is original:
                key = f"{mod_name}.parse_xml"
                if key not in _ORIGINALS:
                    _ORIGINALS[key] = (mod, "parse_xml", original)
                setattr(mod, "parse_xml", guarded_parse_xml)
                patched.append(key)
    return {"patched": sorted(set(patched)), "limits": _LIMITS}


def uninstall() -> None:
    """Restore every attribute patched by :func:`install`."""
    for _key, (obj, attr, original) in list(_ORIGINALS.items()):
        try:
            setattr(obj, attr, original)
        except Exception:  # noqa: BLE001 - best effort during teardown
            pass
    _ORIGINALS.clear()


def guarded_open_package(source: Any, limits: Optional[IntakeLimits] = None) -> BoundedPackage:
    return open_package(source, (limits or _LIMITS).archive)


def guarded_payload(data: Any, limits: Optional[IntakeLimits] = None,
                    expected_digest: Optional[str] = None) -> PayloadVerdict:
    return classify_bytes(data, limits=(limits or _LIMITS).payload,
                          expected_digest=expected_digest)


def read_customxml_equations(package: Any, limits: Optional[IntakeLimits] = None) -> Dict[str, Any]:
    """Decode every customXml equation record in an eqbridge ``Package`` safely.

    Returns ``{"records": {id: record}, "verdicts": [...], "problems": [...]}``.
    Records are only included when their verdict is ``own``.
    """
    lim = limits or _LIMITS
    records: Dict[str, dict] = {}
    verdicts: List[dict] = []
    problems: List[dict] = []
    names = package.names() if hasattr(package, "names") else []
    for name in names:
        low = name.lower()
        if not (low.startswith("customxml/item") and low.endswith(".xml")):
            continue
        try:
            data = package.read_bytes(name) if hasattr(package, "read_bytes") else package.read(name)
        except Exception as exc:  # noqa: BLE001
            problems.append({"part": name, "code": "package.read_failed", "message": str(exc)})
            continue
        try:
            decoded = decode_customxml_records(data, lim)
        except XMLSecurityError as exc:
            problems.append({"part": name, "code": exc.code, "message": str(exc)})
            continue
        for index, (record, verdict) in enumerate(decoded, start=1):
            entry = verdict.to_dict()
            entry.update({"part": name, "locator": f"{name}#equation[{index}]"})
            verdicts.append(entry)
            if verdict.status == "own" and record is not None:
                ident = record.get("id")
                if isinstance(ident, str) and ident:
                    if ident in records:
                        problems.append({"part": name, "code": "equation.duplicate_id",
                                         "message": f"duplicate equation id {ident}"})
                    else:
                        records[ident] = record
    return {"records": records, "verdicts": verdicts, "problems": problems}


def safe_extract_part(package: Any, part_name: str, dest_dir: Any, *,
                      overwrite: bool = False,
                      limits: Optional[IntakeLimits] = None) -> Path:
    """Extract one part from an eqbridge ``Package`` or a ``BoundedPackage``."""
    lim = limits or _LIMITS
    if isinstance(package, BoundedPackage):
        return safe_extract(package, part_name, dest_dir, overwrite=overwrite)
    validate_part_name(part_name, lim.archive)
    if not package.has(part_name):
        raise eqguard.ExtractionError("extract.missing_part", f"no such part: {part_name}")
    data = package.read_bytes(part_name)
    wrapped = bounded_package_from_parts({part_name: data}, lim.archive)
    return safe_extract(wrapped, part_name, dest_dir, overwrite=overwrite)
