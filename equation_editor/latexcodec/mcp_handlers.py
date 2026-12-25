"""MCP tool schemas and handlers for the LaTeX/equation codec.

The module is transport-agnostic: :func:`list_tools` returns MCP ``Tool``
objects (``name``, ``description``, ``inputSchema``) and :func:`call_tool`
implements the MCP ``tools/call`` result shape (``content`` +
``structuredContent`` + ``isError``).  It can be imported by any MCP server
(stdio, HTTP, SSE) or exercised directly in tests.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from . import ast_nodes as A
from .parser import parse_latex, LatexParseError
from .generator import to_latex, to_latex_document
from .mathml import to_mathml, from_mathml, mathml_to_latex
from .openmath import (to_openmath_json, from_openmath_json, to_openmath_xml,
                       from_openmath_xml, openmath_summary)

SERVER_NAME = "latexcodec-mcp"
SERVER_VERSION = "0.4.1.0"
MAX_INPUT_CHARS = 100_000
SUPPORTED_FORMATS = ["auto", "ast", "latex", "unicode", "plain", "mathml",
                     "openmath_json", "openmath_xml", "sympy"]
EXPORT_FORMATS = ["all", "ast", "latex", "mathml", "openmath_json", "openmath_xml", "sympy"]

# ---------------------------------------------------------------------------
# JSON Schemas (MCP inputSchema)
# ---------------------------------------------------------------------------

EQUATION_INPUT_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "equation": {
            "description": "Equation/expression to convert: an AST object, an OpenMath JSON object, "
                           "a LaTeX/Unicode/plain string, or a MathML/OpenMath XML string.",
            "oneOf": [{"type": "string"}, {"type": "object"}],
        },
        "input_format": {
            "type": "string",
            "enum": SUPPORTED_FORMATS,
            "default": "auto",
            "description": "How to interpret 'equation'. 'auto' detects AST dict, OpenMath JSON, "
                           "MathML/OpenMath XML, JSON strings, and otherwise parses LaTeX/Unicode.",
        },
        "display": {"type": "boolean", "default": False},
        "wrap": {"type": "boolean", "default": False,
                 "description": "Wrap the resulting LaTeX in $...$ / $$...$$."},
        "autosize_delims": {"type": "boolean", "default": False,
                            "description": "Render delimiters with \\left...\\right."},
        "explicit_times": {"type": "boolean", "default": False,
                           "description": "Render implicit multiplication with \\cdot."},
        "include_ast": {"type": "boolean", "default": False},
    },
    "required": ["equation"],
    "additionalProperties": False,
}

TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {
        "name": "latex_to_equation",
        "description": "Convert a LaTeX math string (or Unicode math text) into a validated, "
                       "canonical equation AST, canonical LaTeX, Presentation MathML and "
                       "OpenMath. Robust to malformed input: returns warnings/errors and a "
                       "best-effort AST instead of failing.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "latex": {"type": "string", "description": "LaTeX math source (without $ delimiters, or with one layer of $/$$/\\(...\\)/\\[...\\])."},
                "output_format": {
                    "type": "string", "enum": EXPORT_FORMATS, "default": "all",
                    "description": "Which representations to include in the result.",
                },
                "display": {"type": "boolean", "default": False,
                            "description": "Treat the equation as display style."},
                "strict": {"type": "boolean", "default": False,
                           "description": "Fail (ok=false) if any parse warning or error occurs."},
                "canonical_latex": {"type": "boolean", "default": True,
                                    "description": "Return the generator-normalised LaTeX in the 'latex' field."},
            },
            "required": ["latex"],
            "additionalProperties": False,
        },
    },
    {
        "name": "equation_to_latex",
        "description": "Convert a visual equation (AST object, MathML, OpenMath, Unicode/plain text, "
                       "or LaTeX) into clean LaTeX with precedence-aware minimal parentheses.",
        "inputSchema": EQUATION_INPUT_SCHEMA,
    },
    {
        "name": "validate_equation",
        "description": "Validate an equation AST (or any supported input format) against the "
                       "codec schema and report structural problems, warnings and node statistics.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "equation": EQUATION_INPUT_SCHEMA["properties"]["equation"],
                "input_format": EQUATION_INPUT_SCHEMA["properties"]["input_format"],
            },
            "required": ["equation"],
            "additionalProperties": False,
        },
    },
    {
        "name": "normalize_equation",
        "description": "Parse any supported equation format and return its canonical semantic AST, "
                       "canonical LaTeX, and semantic hash (presentation details such as \\left/\\right, "
                       "multiplication signs and brace redundancy are normalised).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "equation": EQUATION_INPUT_SCHEMA["properties"]["equation"],
                "input_format": EQUATION_INPUT_SCHEMA["properties"]["input_format"],
                "sort_terms": {"type": "boolean", "default": False,
                               "description": "Sort commutative addition/multiplication operands in canonical AST."},
            },
            "required": ["equation"],
            "additionalProperties": False,
        },
    },
    {
        "name": "convert_equation_format",
        "description": "Convert between equation formats: ast, latex, mathml, openmath_json, "
                       "openmath_xml and sympy (SymPy srepr/str when SymPy is installed).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "equation": EQUATION_INPUT_SCHEMA["properties"]["equation"],
                "from_format": dict(EQUATION_INPUT_SCHEMA["properties"]["input_format"], default="auto"),
                "to_format": {"type": "string", "enum": ["ast", "latex", "mathml", "openmath_json", "openmath_xml", "sympy"],
                              "default": "latex"},
                "display": {"type": "boolean", "default": False},
            },
            "required": ["equation", "to_format"],
            "additionalProperties": False,
        },
    },
]


def list_tools() -> List[Dict[str, Any]]:
    """Return MCP ``tools/list`` entries (deep-copied)."""
    return json.loads(json.dumps(TOOL_SCHEMAS))


# ---------------------------------------------------------------------------
# Input resolution
# ---------------------------------------------------------------------------


class InputError(ValueError):
    pass


def _check_size(obj: Any) -> None:
    if isinstance(obj, str) and len(obj) > MAX_INPUT_CHARS:
        raise InputError(f"input too long ({len(obj)} > {MAX_INPUT_CHARS} characters)")


def _looks_like_openmath_json(obj: Any) -> bool:
    if isinstance(obj, dict):
        if "kind" in obj and obj.get("kind") in ("OMI", "OMF", "OMV", "OMSTR", "OMS", "OMA", "OMB", "OME"):
            return True
        if "openmath" in obj:
            return True
    return False


def resolve_to_ast(equation: Any, input_format: str = "auto") -> Dict[str, Any]:
    """Resolve any supported input representation to ``{ast, warnings, errors, format}``."""
    warnings: List[str] = []
    errors: List[Dict[str, str]] = []
    fmt = input_format or "auto"
    if isinstance(equation, str):
        _check_size(equation)
    if fmt == "auto":
        if isinstance(equation, dict):
            if _looks_like_openmath_json(equation):
                fmt = "openmath_json"
            elif "type" in equation:
                fmt = "ast"
            else:
                raise InputError("object input must be an AST node (has 'type') or OpenMath JSON ('kind')")
        elif isinstance(equation, str):
            s = equation.strip()
            if s.startswith("<"):
                fmt = "mathml" if ("<math" in s or "MathML" in s) else "openmath_xml"
            elif s.startswith("{") or s.startswith("["):
                try:
                    obj = json.loads(s)
                except Exception:
                    fmt = "latex"
                else:
                    if isinstance(obj, dict) and ("type" in obj or "openmath" in obj or "kind" in obj):
                        fmt = "openmath_json" if _looks_like_openmath_json(obj) else "ast"
                    else:
                        fmt = "latex"
            else:
                fmt = "latex"
        else:
            raise InputError(f"unsupported input type {type(equation).__name__}")

    if fmt == "ast":
        ast = equation
        if isinstance(ast, str):
            try:
                ast = json.loads(ast)
            except Exception as exc:
                raise InputError(f"invalid AST JSON: {exc}") from exc
        if not isinstance(ast, dict):
            raise InputError("AST input must be a JSON object")
        problems = A.validate(ast)
        if problems:
            errors.extend({"raw": "", "message": p} for p in problems)
            if not A.is_valid(ast):
                raise InputError("invalid AST: " + "; ".join(problems[:5]))
        return {"ast": ast, "warnings": warnings, "errors": errors, "format": "ast"}
    if fmt in ("latex", "unicode", "plain"):
        res = parse_latex(equation if isinstance(equation, str) else str(equation))
        warnings.extend(res["warnings"])
        errors.extend(res["errors"])
        return {"ast": res["ast"], "warnings": warnings, "errors": errors, "format": fmt}
    if fmt == "mathml":
        if not isinstance(equation, str):
            raise InputError("MathML input must be a string")
        res = from_mathml(equation)
        warnings.extend(res["warnings"])
        errors.extend(res["errors"])
        return {"ast": res["ast"], "warnings": warnings, "errors": errors, "format": "mathml"}
    if fmt == "openmath_json":
        obj = equation
        if isinstance(obj, str):
            try:
                obj = json.loads(obj)
            except Exception as exc:
                raise InputError(f"invalid OpenMath JSON: {exc}") from exc
        ast = from_openmath_json(obj)
        return {"ast": ast, "warnings": warnings, "errors": errors, "format": "openmath_json"}
    if fmt == "openmath_xml":
        if not isinstance(equation, str):
            raise InputError("OpenMath XML input must be a string")
        ast = from_openmath_xml(equation)
        return {"ast": ast, "warnings": warnings, "errors": errors, "format": "openmath_xml"}
    if fmt == "sympy":
        from .sympy_bridge import sympy_to_ast, sympy_available, SympyUnavailableError
        if not sympy_available():
            raise InputError("SymPy is not installed; 'sympy' input format is unavailable")
        import sympy as sp
        try:
            expr = sp.sympify(equation if isinstance(equation, str) else str(equation))
        except Exception as exc:
            raise InputError(f"could not parse SymPy expression: {exc}") from exc
        return {"ast": sympy_to_ast(expr), "warnings": warnings, "errors": errors, "format": "sympy"}
    raise InputError(f"unsupported input_format {fmt!r}")


# ---------------------------------------------------------------------------
# Tool implementations (pure functions returning structured results)
# ---------------------------------------------------------------------------


def latex_to_equation(arguments: Dict[str, Any]) -> Dict[str, Any]:
    latex = arguments.get("latex")
    if not isinstance(latex, str):
        return {"ok": False, "error": "'latex' must be a string", "warnings": [], "errors": []}
    if len(latex) > MAX_INPUT_CHARS:
        return {"ok": False, "error": f"input too long ({len(latex)} > {MAX_INPUT_CHARS})",
                "warnings": [], "errors": []}
    output_format = arguments.get("output_format", "all")
    if output_format not in EXPORT_FORMATS:
        return {"ok": False, "error": f"invalid output_format {output_format!r}", "warnings": [], "errors": []}
    display = bool(arguments.get("display", False))
    strict = bool(arguments.get("strict", False))
    try:
        res = parse_latex(latex, display=display, strict=strict)
    except LatexParseError as exc:
        return {"ok": False, "error": str(exc), "warnings": exc.warnings, "errors": [{"raw": "", "message": str(exc)}],
                "ast": None, "latex": None}
    except Exception as exc:
        return {"ok": False, "error": f"parse failure: {exc}", "warnings": [], "errors": [{"raw": "", "message": str(exc)}],
                "ast": None, "latex": None}
    ast = res["ast"]
    node_types = A.collect_types(ast)
    has_partial = bool(node_types.get("unknown") or node_types.get("error"))
    result: Dict[str, Any] = {
        "ok": (not res["errors"]) and not has_partial,
        "input": latex,
        "display": bool(res["display"]),
        "warnings": res["warnings"],
        "errors": res["errors"],
    }
    if output_format in ("all", "ast"):
        result["ast"] = ast
    if output_format in ("all", "latex"):
        result["latex"] = to_latex(ast) if arguments.get("canonical_latex", True) else latex
        result["latex_document"] = to_latex_document(ast, display=bool(res["display"]))
    if output_format in ("all", "mathml"):
        result["mathml"] = to_mathml(ast, display=bool(res["display"]))
    if output_format in ("all", "openmath_json"):
        result["openmath_json"] = to_openmath_json(ast)
    if output_format in ("all", "openmath_xml"):
        result["openmath_xml"] = to_openmath_xml(ast)
    if output_format == "sympy":
        try:
            from .sympy_bridge import ast_to_sympy, sympy_available
            if sympy_available():
                sx = ast_to_sympy(ast)
                result["sympy"] = str(sx)
                result["sympy_srepr"] = __import__("sympy").srepr(sx)
            else:
                result["sympy"] = None
                result["warnings"] = result["warnings"] + ["SymPy is not installed"]
        except Exception as exc:
            result["sympy"] = None
            result["warnings"] = result["warnings"] + [f"SymPy conversion failed: {exc}"]
    return result


def equation_to_latex(arguments: Dict[str, Any]) -> Dict[str, Any]:
    equation = arguments.get("equation")
    if equation is None:
        return {"ok": False, "error": "'equation' is required", "warnings": [], "errors": []}
    input_format = arguments.get("input_format", "auto")
    display = bool(arguments.get("display", False))
    wrap = bool(arguments.get("wrap", False))
    try:
        resolved = resolve_to_ast(equation, input_format)
    except InputError as exc:
        return {"ok": False, "error": str(exc), "warnings": [], "errors": [{"raw": "", "message": str(exc)}],
                "latex": None}
    except Exception as exc:
        return {"ok": False, "error": f"conversion failed: {exc}", "warnings": [],
                "errors": [{"raw": "", "message": str(exc)}], "latex": None}
    ast = resolved["ast"]
    options = {
        "autosize_delims": bool(arguments.get("autosize_delims", False)),
        "explicit_times": bool(arguments.get("explicit_times", False)),
    }
    try:
        latex = to_latex(ast, **options)
    except Exception as exc:
        return {"ok": False, "error": f"LaTeX generation failed: {exc}", "warnings": resolved["warnings"],
                "errors": resolved["errors"] + [{"raw": "", "message": str(exc)}], "latex": None}
    if wrap:
        latex_out = to_latex_document(ast, display=display, **options)
    else:
        latex_out = latex
    node_types = A.collect_types(ast)
    result: Dict[str, Any] = {
        "ok": (not resolved["errors"]) and not (node_types.get("unknown") or node_types.get("error")),
        "latex": latex_out,
        "display": display,
        "input_format": resolved["format"],
        "warnings": resolved["warnings"],
        "errors": resolved["errors"],
    }
    if arguments.get("include_ast", False):
        result["ast"] = ast
    return result


def validate_equation(arguments: Dict[str, Any]) -> Dict[str, Any]:
    equation = arguments.get("equation")
    if equation is None:
        return {"ok": False, "valid": False, "error": "'equation' is required", "problems": []}
    input_format = arguments.get("input_format", "auto")
    try:
        resolved = resolve_to_ast(equation, input_format)
    except InputError as exc:
        return {"ok": False, "valid": False, "error": str(exc), "problems": [str(exc)], "warnings": [], "errors": []}
    ast = resolved["ast"]
    problems = A.validate(ast)
    node_types = A.collect_types(ast)
    partial = bool(node_types.get("unknown") or node_types.get("error"))
    return {
        "ok": not problems and not resolved["errors"] and not partial and not resolved["warnings"],
        "valid": not problems and not resolved["errors"] and not partial,
        "input_format": resolved["format"],
        "problems": problems,
        "warnings": resolved["warnings"],
        "errors": resolved["errors"],
        "node_count": A.count_nodes(ast),
        "node_types": A.collect_types(ast),
        "semantic_hash": A.ast_hash(ast),
    }


def normalize_equation(arguments: Dict[str, Any]) -> Dict[str, Any]:
    equation = arguments.get("equation")
    if equation is None:
        return {"ok": False, "error": "'equation' is required", "warnings": [], "errors": []}
    input_format = arguments.get("input_format", "auto")
    try:
        resolved = resolve_to_ast(equation, input_format)
    except InputError as exc:
        return {"ok": False, "error": str(exc), "warnings": [], "errors": [{"raw": "", "message": str(exc)}]}
    ast = resolved["ast"]
    canon = A.canonicalize(ast, flatten=True, sort=bool(arguments.get("sort_terms", False)))
    return {
        "ok": not resolved["errors"],
        "ast": canon,
        "latex": to_latex(ast),
        "canonical_latex": to_latex(canon),
        "semantic_hash": A.ast_hash(ast),
        "semantic_key": A.semantic_key(ast),
        "input_format": resolved["format"],
        "warnings": resolved["warnings"],
        "errors": resolved["errors"],
    }


def convert_equation_format(arguments: Dict[str, Any]) -> Dict[str, Any]:
    equation = arguments.get("equation")
    if equation is None:
        return {"ok": False, "error": "'equation' is required", "warnings": [], "errors": []}
    from_format = arguments.get("from_format", "auto")
    to_format = arguments.get("to_format", "latex")
    display = bool(arguments.get("display", False))
    try:
        resolved = resolve_to_ast(equation, from_format)
    except InputError as exc:
        return {"ok": False, "error": str(exc), "warnings": [], "errors": [{"raw": "", "message": str(exc)}]}
    ast = resolved["ast"]
    warnings = list(resolved["warnings"])
    errors = list(resolved["errors"])
    value: Any
    if to_format == "ast":
        value = ast
    elif to_format == "latex":
        value = to_latex(ast)
    elif to_format == "mathml":
        value = to_mathml(ast, display=display)
    elif to_format == "openmath_json":
        value = to_openmath_json(ast)
    elif to_format == "openmath_xml":
        value = to_openmath_xml(ast)
    elif to_format == "sympy":
        try:
            from .sympy_bridge import ast_to_sympy, sympy_available
            if not sympy_available():
                return {"ok": False, "error": "SymPy is not installed", "warnings": warnings, "errors": errors}
            import sympy as sp
            sx = ast_to_sympy(ast)
            value = {"str": str(sx), "srepr": sp.srepr(sx)}
        except Exception as exc:
            return {"ok": False, "error": f"SymPy conversion failed: {exc}", "warnings": warnings, "errors": errors}
    else:
        return {"ok": False, "error": f"unsupported to_format {to_format!r}", "warnings": warnings, "errors": errors}
    return {
        "ok": not errors,
        "from_format": resolved["format"],
        "to_format": to_format,
        "result": value,
        "warnings": warnings,
        "errors": errors,
    }


HANDLERS = {
    "latex_to_equation": latex_to_equation,
    "equation_to_latex": equation_to_latex,
    "validate_equation": validate_equation,
    "normalize_equation": normalize_equation,
    "convert_equation_format": convert_equation_format,
}


def call_tool(name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """MCP ``tools/call`` implementation.

    Returns ``{"content": [...], "structuredContent": {...}, "isError": bool}``.
    Raises :class:`KeyError` for unknown tool names (mapped to JSON-RPC error
    ``-32602`` by the server).
    """
    if name not in HANDLERS:
        raise KeyError(f"unknown tool {name!r}")
    args = arguments if isinstance(arguments, dict) else {}
    try:
        result = HANDLERS[name](args)
    except Exception as exc:  # defensive: never crash the server
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "warnings": [], "errors": []}
    # Text content: prefer concise canonical LaTeX, otherwise JSON.
    if name in ("equation_to_latex",) and isinstance(result.get("latex"), str) and result.get("ok"):
        text = result["latex"]
    elif name == "latex_to_equation" and isinstance(result.get("latex"), str) and result.get("ok"):
        text = result["latex"]
    elif name == "convert_equation_format" and isinstance(result.get("result"), str) and result.get("ok"):
        text = result["result"]
    else:
        text = json.dumps(result, ensure_ascii=False, indent=2)
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": result,
        "isError": not bool(result.get("ok", False)),
    }
