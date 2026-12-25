"""Interpreter for user-supplied TDL output translators.

Translator files are always supplied by the user (source text, a file map, or
a path on disk).  No translator rules are bundled with Formularly.
"""
from __future__ import annotations

from typing import Any, Dict

from .parser import (
    TDL_DEFAULT_SETTINGS,
    TDL_DIALECT_INPUT,
    TDL_DIALECT_OUTPUT,
    TDLError,
    TDLParseError,
    TDLRule,
    TDLDocument,
    TDLUnsupportedError,
    inspect_tdl,
    load_tdl_file,
    parse_tdl,
)
from .engine import TDLTranslator, create_tdl_translator, translate_with_tdl
from .ast_adapter import (
    ast_to_tdl_objects,
    codec_to_formularly,
    equation_from_source,
    equation_to_source,
)


def translate_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Translate an equation from a JSON request payload.

    Recognised fields: ``tdl`` (translator source), ``files`` (include map),
    ``filename``, ``format``/``from`` (latex, mathml, ast/json, text),
    ``source``/``input``/``latex``/``mathml``/``ast``, ``inline`` and
    ``eqn_data``/``eqnData``.
    """
    if not isinstance(payload, dict):
        raise ValueError("Request payload must be a JSON object")
    tdl_source = payload.get("tdl")
    if not isinstance(tdl_source, str) or not tdl_source.strip():
        raise ValueError("Missing 'tdl' translator source")
    files = payload.get("files") or {}
    if not isinstance(files, dict):
        raise ValueError("'files' must be an object mapping names to translator sources")
    filename = str(payload.get("filename") or "supplied.tdl")
    options = {"filename": filename, "files": files}
    if payload.get("warnUnknownVariables") or payload.get("warn_unknown_variables"):
        options["warnUnknownVariables"] = True
    if payload.get("allowOutsideRoot") or payload.get("allow_outside_root"):
        options["allowOutsideRoot"] = True
    document = parse_tdl(tdl_source, options)
    fmt = str(payload.get("format") or payload.get("from") or "latex").lower()
    if "ast" in payload and isinstance(payload["ast"], (dict, list)):
        source = payload["ast"]
        fmt = "json"
    else:
        source = payload.get("source")
        if source is None:
            source = payload.get("input")
        if source is None:
            source = payload.get("latex") if payload.get("latex") is not None else payload.get("mathml")
        if source is None:
            source = ""
        if isinstance(source, (dict, list)):
            source = __import__("json").dumps(source, ensure_ascii=False)
    inline = bool(payload.get("inline"))
    if fmt in ("ast", "json", "eqe") and isinstance(payload.get("ast"), (dict, list)):
        doc = ast_to_tdl_objects(payload["ast"], {"inline": inline})
        translator = TDLTranslator(document, {**options, "inline": inline})
        ctx_result = translator.translate_detailed(payload["ast"], {
            "inline": inline,
            "eqnData": payload.get("eqn_data", payload.get("eqnData")),
        })
        return {"ok": True, **ctx_result}
    doc_ast = equation_from_source(str(source), fmt, {"inline": inline})
    translator = TDLTranslator(document, {**options, "inline": inline})
    detailed = translator.translate_detailed(doc_ast, {
        "inline": inline,
        "eqnData": payload.get("eqn_data", payload.get("eqnData")),
    })
    return {"ok": True, **detailed}


__all__ = [
    "TDL_DEFAULT_SETTINGS",
    "TDL_DIALECT_INPUT",
    "TDL_DIALECT_OUTPUT",
    "TDLError",
    "TDLParseError",
    "TDLRule",
    "TDLDocument",
    "TDLUnsupportedError",
    "TDLTranslator",
    "parse_tdl",
    "inspect_tdl",
    "load_tdl_file",
    "create_tdl_translator",
    "translate_with_tdl",
    "ast_to_tdl_objects",
    "codec_to_formularly",
    "equation_from_source",
    "equation_to_source",
    "translate_payload",
]
