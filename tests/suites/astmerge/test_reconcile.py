"""Reconcile comparison and save-back merge helpers."""
from __future__ import annotations

import json
import unittest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402
from astmerge import (
    canonical_hash,
    compare_for_reconcile,
    compare_record_for_reconcile,
    merge3,
    merge_equation_records,
    normalize_ast,
    reconcile_merge,
    reconcile_record_merge,
    semantic_hash,
)


class Sidecar:
    def __init__(self, eq_id, rev, ast):
        self.id = eq_id
        self.rev = rev
        self.ast = ast


def doc(*children, style='display'):
    return support.math_doc(*children, style=style)


class CompareForReconcileTests(unittest.TestCase):
    def test_identical_ast_is_clean(self):
        ast = doc(support.ch('x', 'variable'), support.ch('=', 'relation'),
                  support.ch('1', 'number'))
        report = compare_for_reconcile(ast, ast)
        self.assertTrue(report['clean'])
        self.assertEqual(report['reason'], 'identical')
        self.assertFalse(report['external_edit'])
        self.assertEqual(report['changes'], [])
        self.assertTrue(report['canonical_equal'])
        self.assertTrue(report['semantic_equal'])

    def test_formatting_rewrite_is_clean(self):
        stored = doc(support.ch('E', 'variable'), support.ch('=', 'relation'),
                     support.frac([support.ch('m', 'variable')], [support.ch('c', 'variable')]),
                     support.ch('2', 'number'))
        live = json.loads(json.dumps(stored))
        live['style'] = 'inline'
        live['children'][0]['color'] = '#111111'
        live['children'][2]['props']['variant'] = 'bar'
        report = compare_for_reconcile(stored, live)
        self.assertTrue(report['clean'])
        self.assertEqual(report['reason'], 'formatting_only')
        self.assertFalse(report['external_edit'])
        self.assertEqual(report['changes'], [])
        self.assertFalse(report['canonical_equal'])
        self.assertTrue(report['semantic_equal'])
        self.assertNotEqual(report['stored_canonical_hash'], report['live_canonical_hash'])
        self.assertEqual(report['stored_semantic_hash'], report['live_semantic_hash'])

    def test_split_runs_and_row_wrapper_are_clean(self):
        stored = doc(support.ch('abc', 'variable'))
        live = doc({'type': 'row', 'children': [
            support.ch('a', 'variable'), support.ch('b', 'variable'), support.ch('c', 'variable')]})
        report = compare_for_reconcile(stored, live)
        self.assertTrue(report['clean'])
        self.assertEqual(report['reason'], 'formatting_only')

    def test_semantic_change_reported_with_diff(self):
        stored = doc(support.ch('x', 'variable'), support.ch('=', 'relation'),
                     support.ch('1', 'number'))
        live = doc(support.ch('x', 'variable'), support.ch('=', 'relation'),
                   support.ch('2', 'number'))
        report = compare_for_reconcile(stored, live)
        self.assertFalse(report['clean'])
        self.assertEqual(report['reason'], 'semantic_change')
        self.assertTrue(report['external_edit'])
        self.assertEqual(len(report['changes']), 1)
        self.assertEqual(report['changes'][0]['path'], '/children/2/value')
        self.assertEqual(report['diff']['counts']['set'], 1)
        json.dumps(report, ensure_ascii=False)

    def test_nested_change_is_external_edit(self):
        stored = doc(support.frac([support.ch('1', 'number')], [support.ch('2', 'number')]))
        live = doc(support.frac([support.ch('1', 'number')], [support.ch('3', 'number')]))
        report = compare_for_reconcile(stored, live)
        self.assertTrue(report['external_edit'])
        self.assertEqual(report['changes'][0]['path'], '/children/0/slots/1/0/value')

    def test_empty_cases(self):
        empty = doc()
        self.assertTrue(compare_for_reconcile(empty, empty)['clean'])
        self.assertEqual(compare_for_reconcile(empty, empty)['reason'], 'empty')
        report = compare_for_reconcile(empty, doc(support.ch('x', 'variable')))
        self.assertFalse(report['clean'])
        self.assertEqual(report['reason'], 'empty_stored')
        self.assertTrue(report['external_edit'])
        report = compare_for_reconcile(doc(support.ch('x', 'variable')), empty)
        self.assertTrue(report['external_edit'])

    def test_include_style_switch(self):
        a = support.math_doc(support.ch('x', 'variable'), style='display')
        b = support.math_doc(support.ch('x', 'variable'), style='inline')
        self.assertTrue(compare_for_reconcile(a, b)['clean'])
        report = compare_for_reconcile(a, b, include_style=True)
        self.assertFalse(report['clean'])
        self.assertEqual(report['reason'], 'semantic_change')


class ReconcileMergeTests(unittest.TestCase):
    def test_editor_save_when_document_unchanged(self):
        base = doc(support.ch('x', 'variable'))
        edited = doc(support.ch('y', 'variable'))
        result = reconcile_merge(base, base, edited)
        self.assertTrue(result['ok'])
        self.assertTrue(result['base_unchanged'])
        self.assertEqual(result['ast']['children'][0]['value'], 'y')

    def test_live_edit_and_editor_edit_merge(self):
        base = doc(support.ch('x', 'variable'), support.ch('+', 'operator'),
                   support.ch('1', 'number'))
        live = doc(support.ch('x', 'variable'), support.ch('+', 'operator'),
                   support.ch('2', 'number'))
        edited = doc(support.ch('y', 'variable'), support.ch('+', 'operator'),
                     support.ch('1', 'number'))
        result = reconcile_merge(base, live, edited)
        self.assertTrue(result['ok'], result['conflicts'])
        self.assertFalse(result['base_unchanged'])
        values = [c.get('value') for c in result['ast']['children']]
        self.assertEqual(values, ['y', '+', '2'])

    def test_live_edit_wins_after_formatting_noise(self):
        base = doc(support.ch('x', 'variable'))
        live = doc(support.ch('x', 'variable', color='red'))
        edited = doc(support.ch('z', 'variable'))
        result = reconcile_merge(base, live, edited)
        self.assertTrue(result['ok'])
        self.assertTrue(result['base_unchanged'])
        self.assertEqual(result['ast']['children'][0]['value'], 'z')

    def test_conflicting_edit_reported(self):
        base = doc(support.ch('x', 'variable'))
        live = doc(support.ch('a', 'variable'))
        edited = doc(support.ch('b', 'variable'))
        result = reconcile_merge(base, live, edited)
        self.assertFalse(result['ok'])
        self.assertEqual(result['conflicts'][0]['base'], 'x')
        self.assertEqual(result['conflicts'][0]['ours'], 'a')
        self.assertEqual(result['conflicts'][0]['theirs'], 'b')

    def test_reconcile_record_merge_lineage(self):
        record = {'id': 'eq_REC1', 'rev': 3,
                  'ast': doc(support.ch('x', 'variable'), support.ch('=', 'relation'),
                             support.ch('1', 'number'))}
        live = doc(support.ch('x', 'variable'), support.ch('=', 'relation'),
                   support.ch('5', 'number'))
        edited = doc(support.ch('y', 'variable'), support.ch('=', 'relation'),
                     support.ch('1', 'number'))
        result = reconcile_record_merge(record, live, edited)
        self.assertTrue(result['ok'], result['conflicts'])
        self.assertEqual(result['id'], 'eq_REC1')
        self.assertEqual(result['lineage']['base_rev'], 3)
        self.assertEqual(result['lineage']['rev'], 5)
        self.assertFalse(result['base_unchanged'])
        values = [c.get('value') for c in result['ast']['children']]
        self.assertEqual(values, ['y', '=', '5'])

    def test_reconcile_record_merge_unchanged_document(self):
        record = {'id': 'eq_REC2', 'rev': 1,
                  'ast': doc(support.ch('x', 'variable'))}
        edited = doc(support.ch('y', 'variable'))
        result = reconcile_record_merge(record, record['ast'], edited)
        self.assertTrue(result['ok'])
        self.assertTrue(result['base_unchanged'])
        self.assertEqual(result['lineage']['rev'], 2)
        self.assertEqual(result['lineage']['parents'], [1])


class ObjectRecordTests(unittest.TestCase):
    def test_record_helpers_accept_attribute_objects(self):
        base = Sidecar('eq_OBJ', 2, doc(support.ch('x', 'variable')))
        live = doc(support.ch('a', 'variable'))
        edited = doc(support.ch('b', 'variable'))
        report = compare_record_for_reconcile(base, base.ast)
        self.assertTrue(report['clean'])
        result = reconcile_record_merge(base, live, edited, policy='theirs')
        self.assertFalse(result['ok'])
        self.assertEqual(result['id'], 'eq_OBJ')
        self.assertEqual(result['ast']['children'][0]['value'], 'b')
        self.assertEqual(result['lineage']['rev'], 4)
        merged = merge_equation_records(
            base, Sidecar('eq_OBJ', 3, base.ast), Sidecar('eq_OBJ', 4, doc(support.ch('y', 'variable'))))
        self.assertEqual(merged['lineage']['rev'], 5)
        self.assertEqual(merged['id'], 'eq_OBJ')


class RepoOmmlParityTests(unittest.TestCase):
    """Semantic equivalence agrees with the OMML semantic hash in the app."""

    @classmethod
    def setUpClass(cls):
        import sys
        repo = str(support.REPO_ROOT)
        if not support.repo_file('equation_editor', 'ast_bridge.py').exists():
            raise unittest.SkipTest('application sources not present')
        if repo not in sys.path:
            sys.path.insert(0, repo)
        try:
            from equation_editor.ast_bridge import js_ast_to_omml
            from equation_editor.eqbridge import omml as omml
        except Exception as exc:  # pragma: no cover - optional dependency
            raise unittest.SkipTest(f'application bridge unavailable: {exc}')
        cls.js_ast_to_omml = staticmethod(js_ast_to_omml)
        cls.omml = omml

    def _omml_hash(self, ast):
        return self.omml.semantic_hash(self.js_ast_to_omml(ast))

    def test_equivalent_forms_produce_same_omml_hash(self):
        base = doc(support.ch('x', 'variable'), support.ch('=', 'relation'),
                   support.frac([support.ch('1', 'number')], [support.ch('2', 'number')]))
        variants = []
        formatted = json.loads(json.dumps(base))
        formatted['children'][0]['color'] = '#ff0000'
        formatted['children'][2]['props']['variant'] = 'bar'
        variants.append(formatted)
        wrapped = doc({'type': 'row', 'children': [
            support.ch('x', 'variable'), support.ch('=', 'relation')]},
            support.frac([support.ch('1', 'number')], [support.ch('2', 'number')]))
        variants.append(wrapped)
        run_base = doc(support.frac([support.ch('xy', 'variable')],
                                    [support.ch('2', 'number')]))
        split = doc(support.frac([support.ch('x', 'variable'), support.ch('y', 'variable')],
                                 [support.ch('2', 'number')]))
        self.assertEqual(self._omml_hash(run_base), self._omml_hash(split))
        self.assertTrue(compare_for_reconcile(run_base, split)['clean'])
        reference = self._omml_hash(base)
        for variant in variants:
            self.assertEqual(self._omml_hash(variant), reference)
            self.assertTrue(compare_for_reconcile(base, variant)['clean'])

    def test_math_style_change_changes_omml_hash(self):
        base = doc(support.ch('x', 'variable'))
        bold = doc(support.ch('x', 'variable', style='bold'))
        self.assertNotEqual(self._omml_hash(base), self._omml_hash(bold))
        self.assertFalse(compare_for_reconcile(base, bold)['clean'])

    def test_semantic_change_changes_omml_hash(self):
        base = doc(support.ch('x', 'variable'), support.ch('=', 'relation'),
                   support.ch('1', 'number'))
        changed = doc(support.ch('x', 'variable'), support.ch('=', 'relation'),
                      support.ch('2', 'number'))
        self.assertNotEqual(self._omml_hash(base), self._omml_hash(changed))
        self.assertFalse(compare_for_reconcile(base, changed)['clean'])

    def test_example_equation_reconcile(self):
        path = support.repo_file('examples', 'quadratic-formula.eqe')
        if not path.exists():
            self.skipTest('example file not present')
        wrapper = json.loads(path.read_text(encoding='utf-8'))
        stored = wrapper['ast']
        from astmerge import normalize_ast as norm
        live = norm(stored)
        live['style'] = 'inline'
        report = compare_for_reconcile(stored, live)
        self.assertTrue(report['clean'])
        edited = json.loads(json.dumps(stored))
        edited['children'][0]['value'] = 't'
        changed = compare_for_reconcile(stored, edited)
        self.assertTrue(changed['external_edit'])
        self.assertTrue(changed['changes'])

    def test_colour_edit_preserved_while_content_merges(self):
        base = doc(support.ch('a', 'variable'), support.ch('+', 'operator'),
                   support.ch('b', 'variable'))
        coloured = json.loads(json.dumps(base))
        coloured['children'][0]['color'] = '#123456'
        edited = json.loads(json.dumps(base))
        edited['children'][2]['value'] = 'c'
        result = merge3(base, coloured, edited)
        self.assertTrue(result['ok'])
        self.assertEqual(result['ast']['children'][0]['color'], '#123456')
        self.assertEqual(result['ast']['children'][2]['value'], 'c')
        self.assertTrue(compare_for_reconcile(edited, result['ast'])['clean'])


if __name__ == '__main__':
    unittest.main()
