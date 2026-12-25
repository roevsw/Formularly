"""Bridge between AST comparison and the document reconcile workflow.

Documents store a lossless AST sidecar next to each equation object
(``customXml`` record for Word, tags/customXml for PowerPoint).  When a package
is reopened the stored AST is compared with the AST recovered from the live
object.  A rewrite that only changes presentation attributes must not be
reported as an external edit; a real content change must be.

``compare_for_reconcile`` classifies the pair as ``identical``,
``formatting_only``, ``semantic_change`` or ``empty``.  ``reconcile_merge``
combines a live document edit with an editor save on top of the stored AST.
"""
from __future__ import annotations

from typing import Any, Dict

from .canonical import canonical_hash, normalize_ast
from .diff import diff_ast
from .merge import merge3, record_field
from .semantic import semantic_hash


def _is_empty(ast: Any) -> bool:
    if not isinstance(ast, dict):
        return True
    if ast.get('type') not in (None, 'math', 'row'):
        return False
    children = ast.get('children')
    return not children


def compare_for_reconcile(stored_ast: Any, live_ast: Any, *,
                          include_style: bool = False) -> Dict[str, Any]:
    """Compare a stored sidecar AST with the AST recovered from the document.

    Returns ``clean`` (true when the stored copy is still authoritative),
    ``reason``, both hashes, and the semantic diff when content changed.
    """
    stored = normalize_ast(stored_ast)
    live = normalize_ast(live_ast)
    stored_canonical = canonical_hash(stored)
    live_canonical = canonical_hash(live)
    stored_semantic = semantic_hash(stored, include_style=include_style)
    live_semantic = semantic_hash(live, include_style=include_style)

    report: Dict[str, Any] = {
        'stored_canonical_hash': stored_canonical,
        'live_canonical_hash': live_canonical,
        'stored_semantic_hash': stored_semantic,
        'live_semantic_hash': live_semantic,
        'canonical_equal': stored_canonical == live_canonical,
        'semantic_equal': stored_semantic == live_semantic,
    }

    if _is_empty(stored) and _is_empty(live):
        report.update({'clean': True, 'reason': 'empty', 'external_edit': False, 'changes': []})
        return report
    if _is_empty(stored):
        report.update({'clean': False, 'reason': 'empty_stored', 'external_edit': True,
                       'changes': diff_ast(stored, live, semantic=False, include_style=include_style)['changes']})
        return report
    if stored_semantic == live_semantic:
        reason = 'identical' if stored_canonical == live_canonical else 'formatting_only'
        report.update({'clean': True, 'reason': reason, 'external_edit': False, 'changes': []})
        return report

    diff = diff_ast(stored, live, semantic=True, include_style=include_style)
    report.update({
        'clean': False,
        'reason': 'semantic_change',
        'external_edit': True,
        'changes': diff['changes'],
        'diff': diff,
    })
    return report


def reconcile_merge(stored_ast: Any, live_ast: Any, edited_ast: Any, *,
                    policy: str = 'ours') -> Dict[str, Any]:
    """Merge an editor save with a potentially newer live document copy.

    ``stored_ast`` is the common ancestor, ``live_ast`` is what the document
    currently holds and ``edited_ast`` is the equation being written back.  If
    the document did not change in the meantime the editor save applies
    directly; otherwise both edits are merged.
    """
    stored = normalize_ast(stored_ast)
    live = normalize_ast(live_ast)
    edited = normalize_ast(edited_ast)
    result = merge3(stored, live, edited, policy=policy)
    result['base_unchanged'] = semantic_hash(live) == semantic_hash(stored)
    return result

def reconcile_record_merge(stored_record: Dict[str, Any], live_ast: Any,
                           edited_ast: Any, *, policy: str = 'ours') -> Dict[str, Any]:
    """Record-level variant of :func:`reconcile_merge` with revision lineage.

    When the live document still matches the stored copy the editor save becomes
    the next revision (``stored_rev + 1``).  When the live document changed in
    the meantime, both the document and the editor copy are revisions of the
    stored one and the merged tree becomes ``stored_rev + 2``.
    """
    stored_ast = record_field(stored_record, 'ast', {})
    result = reconcile_merge(stored_ast, live_ast, edited_ast, policy=policy)
    try:
        stored_rev = int(record_field(stored_record, 'rev', 1) or 1)
    except (TypeError, ValueError):
        stored_rev = 1
    if result.get('base_unchanged'):
        ours_rev = stored_rev
        theirs_rev = stored_rev + 1
        next_rev = stored_rev + 1
        parents = [stored_rev]
    else:
        ours_rev = stored_rev + 1
        theirs_rev = stored_rev + 1
        next_rev = stored_rev + 2
        parents = [stored_rev + 1]
    result['id'] = record_field(stored_record, 'id')
    result['lineage'] = {
        'base_rev': stored_rev,
        'ours_rev': ours_rev,
        'theirs_rev': theirs_rev,
        'rev': next_rev,
        'parents': parents,
    }
    return result


def compare_record_for_reconcile(record: Any, live_ast: Any, *,
                                 include_style: bool = False) -> Dict[str, Any]:
    """Compare a sidecar record (mapping or object) with a live AST."""
    return compare_for_reconcile(record_field(record, 'ast', {}), live_ast,
                                 include_style=include_style)


__all__ = [
    'compare_for_reconcile', 'compare_record_for_reconcile', 'reconcile_merge',
    'reconcile_record_merge',
]
