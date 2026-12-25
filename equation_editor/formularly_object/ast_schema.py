"""Validation of the editor AST as it is stored inside a payload.

The node vocabulary follows the editor's own AST (see ``app/js/core/ast.js``
and the AST node reference in ``docs/FILE-FORMAT.md``).  Validation is
deliberately structural: it protects readers from crashes and from payloads
that would not survive a round trip, without second-guessing the editor about
which templates exist beyond the published catalogue.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Optional

from . import constants as C
from .report import ValidationReport

_JSON_SCALARS = (str, int, float, bool, type(None))


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_json_value(value: Any, path: str, rep: ValidationReport, depth: int = 0) -> None:
    if depth > C.MAX_AST_DEPTH:
        rep.error("ast.props_too_deep", "property value is nested too deeply", path)
        return
    if isinstance(value, _JSON_SCALARS):
        if isinstance(value, str):
            if "\x00" in value:
                rep.error("ast.nul_string", "string contains a NUL character", path)
            if len(value) > C.MAX_STRING_LENGTH:
                rep.error("ast.string_too_long", "string is longer than the allowed limit", path)
        elif isinstance(value, float) and not math.isfinite(value):
            rep.error("ast.non_finite_number", "numbers must be finite", path)
        return
    if isinstance(value, list):
        for i, item in enumerate(value):
            _check_json_value(item, f"{path}.{i}", rep, depth + 1)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                rep.error("ast.non_string_key", "object keys must be strings", path)
                continue
            _check_json_value(item, f"{path}.{key}", rep, depth + 1)
        return
    rep.error("ast.non_json_value", f"{type(value).__name__} cannot be stored in JSON", path)


class _Walker:
    def __init__(self, rep: ValidationReport, strict: bool) -> None:
        self.rep = rep
        self.strict = strict
        self.nodes = 0
        self.max_depth = 0

    # -- sequence helpers --------------------------------------------------
    def sequence(self, seq: Any, path: str, depth: int) -> None:
        if seq is None:
            return
        if not isinstance(seq, list):
            self.rep.error("ast.sequence_not_list", "expected a list of nodes", path)
            return
        for i, node in enumerate(seq):
            self.node(node, f"{path}.{i}" if path else str(i), depth + 1)

    def slots(self, node: Dict[str, Any], path: str, depth: int, *, required: bool = True) -> None:
        slots = node.get("slots")
        if slots is None:
            if required:
                self.rep.error("ast.slots_missing", "node has no slots list", path)
            return
        if not isinstance(slots, list):
            self.rep.error("ast.slots_not_list", "slots must be a list of node lists", f"{path}.slots")
            return
        for i, slot in enumerate(slots):
            if not isinstance(slot, list):
                self.rep.error("ast.slot_not_list", "each slot must be a list of nodes", f"{path}.slots.{i}")
                continue
            self.sequence(slot, f"{path}.slots.{i}", depth)

    # -- nodes -------------------------------------------------------------
    def node(self, node: Any, path: str, depth: int) -> None:
        if depth > C.MAX_AST_DEPTH:
            self.rep.error("ast.too_deep", f"AST is deeper than {C.MAX_AST_DEPTH} levels", path)
            return
        self.max_depth = max(self.max_depth, depth)
        self.nodes += 1
        if self.nodes > C.MAX_AST_NODES:
            if self.nodes == C.MAX_AST_NODES + 1:
                self.rep.error("ast.too_many_nodes", f"AST has more than {C.MAX_AST_NODES} nodes", path)
            return
        if not isinstance(node, dict):
            self.rep.error("ast.node_not_object", f"node must be an object, got {type(node).__name__}", path)
            return
        node_type = node.get("type")
        if not isinstance(node_type, str) or not node_type:
            self.rep.error("ast.node_type_missing", "node has no type", path)
            return
        if node_type not in C.NODE_TYPES:
            code = "ast.unknown_node_type" if self.strict else None
            if code:
                self.rep.error(code, f"unknown node type {node_type!r}", path)
            else:
                self.rep.warn("ast.unknown_node_type", f"unknown node type {node_type!r}", path)

        # Common optional attributes.
        for key in ("color", "style"):
            if key in node and node[key] is not None and not isinstance(node[key], str):
                self.rep.error(f"ast.{key}_not_string", f"{key} must be a string", f"{path}.{key}")
        if "props" in node and node["props"] is not None:
            if not isinstance(node["props"], dict):
                self.rep.error("ast.props_not_object", "props must be an object", f"{path}.props")
            else:
                _check_json_value(node["props"], f"{path}.props", self.rep)

        if node_type == "char":
            value = node.get("value")
            if not isinstance(value, str):
                self.rep.error("ast.char_value", "char node needs a string value", f"{path}.value")
            elif "\x00" in value:
                self.rep.error("ast.nul_string", "char value contains a NUL character", f"{path}.value")
            role = node.get("role")
            if role is None:
                self.rep.warn("ast.role_missing", "char node has no role", f"{path}.role")
            elif role not in C.ROLES:
                (self.rep.error if self.strict else self.rep.warn)(
                    "ast.role_unknown", f"unknown role {role!r}", f"{path}.role")
            return

        if node_type == "text":
            text = node.get("text")
            if not isinstance(text, str):
                self.rep.error("ast.text_value", "text node needs a string text", f"{path}.text")
            elif "\x00" in text:
                self.rep.error("ast.nul_string", "text contains a NUL character", f"{path}.text")
            role = node.get("role")
            if role is not None and role not in C.ROLES:
                (self.rep.error if self.strict else self.rep.warn)(
                    "ast.role_unknown", f"unknown role {role!r}", f"{path}.role")
            return

        if node_type == "space":
            width = node.get("width")
            if width is not None and width not in C.SPACE_WIDTHS:
                (self.rep.error if self.strict else self.rep.warn)(
                    "ast.space_width_unknown", f"unknown space width {width!r}", f"{path}.width")
            em = node.get("em")
            if em is not None and (not _is_number(em) or not math.isfinite(em) or em < 0):
                self.rep.error("ast.space_em_invalid", "em must be a non-negative number", f"{path}.em")
            return

        if node_type == "template":
            name = node.get("template")
            if not isinstance(name, str) or not name:
                self.rep.error("ast.template_name_missing", "template node needs a template name", f"{path}.template")
            elif name not in C.TEMPLATE_NAMES:
                (self.rep.error if self.strict else self.rep.warn)(
                    "ast.template_unknown", f"unknown template {name!r}", f"{path}.template")
            self.slots(node, path, depth)
            return

        if node_type == "matrix":
            rows = node.get("rows")
            if not isinstance(rows, list):
                self.rep.error("ast.matrix_rows_missing", "matrix needs a rows list", f"{path}.rows")
                return
            for r, row in enumerate(rows):
                rpath = f"{path}.rows.{r}"
                if isinstance(row, dict):
                    cells = row.get("cells")
                    if not isinstance(cells, list):
                        self.rep.error("ast.matrix_cells_missing", "matrix row needs a cells list", rpath)
                        continue
                elif isinstance(row, list) and not self.strict:
                    self.rep.warn("ast.matrix_row_legacy", "matrix row should be an object with cells", rpath)
                    cells = row
                else:
                    self.rep.error("ast.matrix_row_invalid", "matrix row must be an object with cells", rpath)
                    continue
                for c, cell in enumerate(cells):
                    if not isinstance(cell, list):
                        self.rep.error("ast.matrix_cell_not_list", "matrix cell must be a list of nodes", f"{rpath}.cells.{c}")
                        continue
                    self.sequence(cell, f"{rpath}.cells.{c}", depth)
            return

        if node_type == "pile":
            rows = node.get("rows")
            if not isinstance(rows, list):
                self.rep.error("ast.pile_rows_missing", "pile needs a rows list", f"{path}.rows")
                return
            for r, row in enumerate(rows):
                if not isinstance(row, list):
                    self.rep.error("ast.pile_row_not_list", "pile row must be a list of nodes", f"{path}.rows.{r}")
                    continue
                self.sequence(row, f"{path}.rows.{r}", depth)
            return

        if node_type == "row":
            children = node.get("children")
            if not isinstance(children, list):
                self.rep.error("ast.row_children_missing", "row needs a children list", f"{path}.children")
                return
            self.sequence(children, f"{path}.children", depth)
            return

        if node_type in C.SLOT_NODE_TYPES:
            self.slots(node, path, depth)
            kind = node.get("kind")
            if kind is not None and not isinstance(kind, str):
                self.rep.error("ast.kind_not_string", "kind must be a string", f"{path}.kind")
            return

        if node_type == "chem-structure":
            self._require_prop(node, path, "smiles", str)
            return
        if node_type == "orbital":
            self._require_prop(node, path, "config", None)
            return
        if node_type == "lewis":
            self._require_prop(node, path, "element", str)
            return

    def _require_prop(self, node: Dict[str, Any], path: str, key: str, kind: Optional[type]) -> None:
        props = node.get("props")
        if not isinstance(props, dict) or props.get(key) in (None, ""):
            self.rep.error(f"ast.{key}_missing", f"{node.get('type')} node needs props.{key}", f"{path}.props.{key}")
            return
        value = props[key]
        if kind is not None and not isinstance(value, kind):
            self.rep.error(f"ast.{key}_invalid", f"props.{key} has the wrong type", f"{path}.props.{key}")


def ast_stats(ast: Dict[str, Any]) -> Dict[str, int]:
    nodes = 0
    max_depth = 0
    chars = 0

    def walk(value: Any, depth: int) -> None:
        nonlocal nodes, max_depth, chars
        if isinstance(value, list):
            for item in value:
                walk(item, depth)
            return
        if not isinstance(value, dict):
            return
        if isinstance(value.get("type"), str):
            nodes += 1
            max_depth = max(max_depth, depth + 1)
            if value.get("type") == "char" and isinstance(value.get("value"), str):
                chars += len(value["value"])
            if value.get("type") == "text" and isinstance(value.get("text"), str):
                chars += len(value["text"])
        for key in ("children", "slots", "rows"):
            if key in value:
                walk(value[key], depth + 1)

    walk(ast, 0)
    return {"nodes": nodes, "depth": max_depth, "characters": chars}


def validate_ast(ast: Any, *, strict: bool = True) -> ValidationReport:
    """Validate the root and every node reachable from it."""
    rep = ValidationReport()
    if not isinstance(ast, dict):
        rep.error("ast.root_not_object", "AST root must be an object", "ast")
        return rep
    if ast.get("type") != "math":
        rep.error("ast.root_type", 'AST root must have type "math"', "ast.type")
    version = ast.get("version")
    if version != 1 or isinstance(version, bool):
        rep.error("ast.root_version", "AST root must have version 1", "ast.version")
    style = ast.get("style")
    if style not in C.KINDS:
        rep.error("ast.root_style", 'AST root style must be "display" or "inline"', "ast.style")
    children = ast.get("children")
    if not isinstance(children, list):
        rep.error("ast.root_children", "AST root needs a children list", "ast.children")
        return rep
    walker = _Walker(rep, strict)
    walker.sequence(children, "ast.children", 1)
    if isinstance(ast.get("metadata"), dict):
        _check_json_value(ast["metadata"], "ast.metadata", rep)
    return rep
