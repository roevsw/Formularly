"""Helpers for legacy and plain-text equation content on the clipboard."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

_MATHML_RE = re.compile(r"<\s*math[\s>]", re.IGNORECASE)
_OMML_RE = re.compile(r"m:oMath|msEquation|urn:schemas-microsoft-com:office:math", re.IGNORECASE)
_LATEX_CMD_RE = re.compile(r"\\[a-zA-Z]+")
_LATEX_SCRIPT_RE = re.compile(r"[\^_{}]")


def ast_plain_text(ast: Any) -> str:
    """A readable linear fallback for an AST (used when no LaTeX is stored)."""
    parts: List[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            if node is not None:
                parts.append(str(node))
            return
        ntype = node.get("type")
        if ntype == "char":
            parts.append(str(node.get("value", "")))
            return
        if ntype == "text":
            parts.append(str(node.get("text", "")))
            return
        if ntype == "space":
            parts.append(" ")
            return
        for key in ("children", "slots", "rows", "cells"):
            if key in node:
                walk(node[key])
                return
        if "value" in node:
            parts.append(str(node["value"]))

    walk(ast)
    text = " ".join("".join(parts).split())
    return text or "Equation"


def looks_like_mathml(text: str) -> bool:
    return bool(text) and bool(_MATHML_RE.search(text))


def looks_like_omml(text: str) -> bool:
    return bool(text) and bool(_OMML_RE.search(text))


def looks_like_latex(text: str) -> bool:
    if not text:
        return False
    stripped = text.strip()
    if not stripped or stripped.startswith("{"):
        return False
    return bool(_LATEX_CMD_RE.search(stripped) or _LATEX_SCRIPT_RE.search(stripped))


def detect_legacy_text(text: str) -> Optional[str]:
    """Classify a plain-text clipboard payload as mathml, omml, latex or text."""
    if not text or not text.strip():
        return None
    if looks_like_mathml(text):
        return "mathml"
    if looks_like_omml(text):
        return "omml"
    if looks_like_latex(text):
        return "latex"
    return "text"


def decode_text(data: Any) -> str:
    if isinstance(data, str):
        return data
    if isinstance(data, (bytes, bytearray, memoryview)):
        return bytes(data).decode("utf-8", "replace")
    return str(data)
