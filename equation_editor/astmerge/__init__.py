"""Semantic normalisation, diff and three-way merge for Formularly ASTs.

The package works on the JSON equation AST used by the Formularly editor
(``app/js/core/ast.js``) and is dependency-free beyond the Python standard
library.

Main entry points
-----------------
``normalize_ast`` / ``validate_ast`` / ``canonical_hash``
    Canonical tree, structural validation and content hashing.
``semantic_form`` / ``semantic_hash`` / ``semantically_equal``
    Presentation-independent comparison for change detection.
``diff_ast`` / ``changed_paths``
    Structural diff with JSON-pointer paths.
``merge3`` / ``merge_equation_records``
    Three-way merge with conflict reporting and revision lineage.
``compare_for_reconcile`` / ``reconcile_merge``
    Helpers for the document reconcile workflow.
"""
from __future__ import annotations

from .canonical import (
    AST_VERSION,
    ROLES,
    canonical_hash,
    canonical_json,
    char,
    classify_role,
    clone,
    create_math,
    iter_nodes,
    json_pointer,
    normalize_ast,
    normalize_node,
    pointer_parts,
    space,
    text,
    validate_ast,
)
from .diff import changed_paths, diff_ast
from .merge import merge3, merge_equation_records
from .reconcile import (compare_for_reconcile, compare_record_for_reconcile,
                        reconcile_merge, reconcile_record_merge)
from .semantic import semantic_form, semantic_hash, semantically_equal

__version__ = '0.4.1.0'

__all__ = [
    'AST_VERSION', 'ROLES', 'canonical_hash', 'canonical_json', 'char',
    'classify_role', 'clone', 'create_math', 'iter_nodes', 'json_pointer',
    'normalize_ast', 'normalize_node', 'pointer_parts', 'space', 'text',
    'validate_ast', 'changed_paths', 'diff_ast', 'merge3',
    'merge_equation_records', 'compare_for_reconcile', 'compare_record_for_reconcile',
    'reconcile_merge', 'reconcile_record_merge', 'semantic_form', 'semantic_hash',
    'semantically_equal',
]
