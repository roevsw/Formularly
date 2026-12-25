"""Formularly OMML interop: conversion, validation and document hooks."""
from __future__ import annotations

from .astmodel import (
    AST_VERSION, PAYLOAD_FORMAT, PAYLOAD_VERSION, OwnEquationObject, ast_equivalent,
    ast_stats, canonical_json, classify_role, create_math, new_equation_id,
    normalize_math, semantic_ast_hash, to_plain_text, validate_ast,
)
from .omml_parse import omml_to_ast, omml_element_to_ast
from .omml_emit import (
    ast_to_omml, ast_to_omml_element, ast_to_omml_para, ast_to_omml_xml,
    ast_to_omml_lxml, omml_lossy_features, validate_omml,
)
from .latex import ast_to_latex
from .opc import Package
from .legacy import LegacyEquation, scan_legacy, scan_report
from .store import parse_store, write_store, collect_own_objects
from .convert import (
    ConversionOptions, auto_convert_on_open, convert_document,
    convert_document_to_report, omml_to_own_object, own_object_to_omml,
    omml_semantic_hash,
)
from .picture import PictureAsset, render_equation_picture
from .to_word import convert_own_document_to_omml
from .integrate import (
    eqpic_available, eqpic_renderer, from_eqbridge_record, picture_payload_from_bytes,
    to_eqbridge_record,
)
from .png_meta import (
    extract_png_payload, embed_png_payload, extract_svg_payload, embed_svg_payload,
)

__version__ = "0.4.1.0"

__all__ = [
    "AST_VERSION", "PAYLOAD_FORMAT", "PAYLOAD_VERSION", "OwnEquationObject",
    "ast_equivalent", "ast_stats", "canonical_json", "classify_role", "create_math",
    "new_equation_id", "normalize_math", "semantic_ast_hash", "to_plain_text",
    "validate_ast", "omml_to_ast", "omml_element_to_ast", "ast_to_omml",
    "ast_to_omml_element", "ast_to_omml_para", "ast_to_omml_xml", "ast_to_omml_lxml",
    "omml_lossy_features", "validate_omml", "ast_to_latex", "Package",
    "LegacyEquation", "scan_legacy", "scan_report", "parse_store", "write_store",
    "collect_own_objects", "ConversionOptions", "convert_document",
    "convert_document_to_report", "omml_to_own_object", "own_object_to_omml",
    "omml_semantic_hash", "PictureAsset", "render_equation_picture",
    "extract_png_payload", "embed_png_payload", "extract_svg_payload",
    "embed_svg_payload", "convert_own_document_to_omml", "eqpic_available",
    "eqpic_renderer", "from_eqbridge_record", "picture_payload_from_bytes",
    "to_eqbridge_record", "auto_convert_on_open", "__version__",
]
