"""Structural diff tests."""
from __future__ import annotations

import json
import unittest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402
from astmerge import changed_paths, diff_ast


def doc(*children):
    return support.math_doc(*children)


class EqualAndFormattingTests(unittest.TestCase):
    def test_identical_treesHaveNoChanges(self):
        eq = doc(support.ch('x', 'variable'), support.ch('=', 'relation'), support.ch('1', 'number'))
        result = diff_ast(eq, eq)
        self.assertTrue(result['equal'])
        self.assertEqual(result['changes'], [])
        self.assertEqual(result['count'], 0)
        self.assertEqual(result['counts'], {'add': 0, 'remove': 0, 'replace': 0, 'set': 0})
        self.assertEqual(result['before_hash'], result['after_hash'])

    def test_shorthand_equivalent_hasNoSemanticChanges(self):
        left = doc(support.ch('x', 'variable'), support.ch('=', 'relation'), support.ch('1', 'number'))
        right = doc(
            {'type': 'row', 'children': [support.ch('x', 'variable'), support.ch('=', 'relation')]},
            support.ch('1', 'number'))
        result = diff_ast(left, right)
        self.assertTrue(result['equal'])
        self.assertTrue(result['semantic'])

    def test_formatting_only_is_equal_semantically_but_not_canonically(self):
        plain = doc(support.ch('x', 'variable'))
        styled = doc(support.ch('x', 'variable', color='#ff0000'))
        semantic = diff_ast(plain, styled)
        self.assertTrue(semantic['equal'])
        canonical = diff_ast(plain, styled, semantic=False)
        self.assertFalse(canonical['equal'])
        self.assertEqual(canonical['count'], 1)
        self.assertEqual(canonical['changes'][0]['op'], 'add')
        self.assertEqual(canonical['changes'][0]['path'], '/children/0/color')

    def test_display_style_change_canonical_only(self):
        display = doc(support.ch('x', 'variable'))
        inline = support.math_doc(support.ch('x', 'variable'), style='inline')
        self.assertTrue(diff_ast(display, inline)['equal'])
        canonical = diff_ast(display, inline, semantic=False)
        self.assertEqual(canonical['changes'], [{'op': 'set', 'path': '/style',
                                                  'before': 'display', 'after': 'inline'}])


class ScalarPathTests(unittest.TestCase):
    def test_char_value_change(self):
        before = doc(support.ch('x', 'variable'))
        after = doc(support.ch('y', 'variable'))
        result = diff_ast(before, after)
        self.assertFalse(result['equal'])
        self.assertEqual(result['changes'], [
            {'op': 'set', 'path': '/children/0/value', 'before': 'x', 'after': 'y'}])

    def test_role_change(self):
        before = doc(support.ch('x', 'variable'))
        after = doc(support.ch('x', 'text'))
        change = diff_ast(before, after)['changes'][0]
        self.assertEqual(change['path'], '/children/0/role')
        self.assertEqual(change['before'], 'variable')
        self.assertEqual(change['after'], 'text')

    def test_style_change_in_canonical_mode(self):
        before = doc(support.ch('x', 'variable'))
        after = doc(support.ch('x', 'variable', style='bold'))
        change = diff_ast(before, after, semantic=False)['changes'][0]
        self.assertEqual(change['op'], 'add')
        self.assertEqual(change['path'], '/children/0/style')
        self.assertEqual(change['node'], 'bold')

    def test_prop_change_reported_by_prop_key(self):
        before = doc(support.frac([support.ch('1', 'number')], [support.ch('2', 'number')]))
        after = doc(support.frac([support.ch('1', 'number')], [support.ch('2', 'number')], variant='slash'))
        change = diff_ast(before, after)['changes'][0]
        self.assertEqual(change['op'], 'add')
        self.assertEqual(change['path'], '/children/0/props/variant')
        self.assertEqual(change['node'], 'slash')

    def test_prop_value_change(self):
        before = doc({'type': 'template', 'template': 'nary',
                      'slots': [[support.ch('x', 'variable')]], 'props': {'limits': 'abovebelow'}})
        after = doc({'type': 'template', 'template': 'nary',
                     'slots': [[support.ch('x', 'variable')]], 'props': {'limits': 'scripts'}})
        change = diff_ast(before, after)['changes'][0]
        self.assertEqual(change, {'op': 'set', 'path': '/children/0/props/limits',
                                  'before': 'abovebelow', 'after': 'scripts'})

    def test_default_prop_reported_as_addition(self):
        before = doc({'type': 'template', 'template': 'nary',
                      'slots': [[support.ch('x', 'variable')]], 'props': {}})
        after = doc({'type': 'template', 'template': 'nary',
                     'slots': [[support.ch('x', 'variable')]], 'props': {'op': '\u220f'}})
        change = diff_ast(before, after)['changes'][0]
        self.assertEqual(change['op'], 'add')
        self.assertEqual(change['path'], '/children/0/props/op')
        self.assertEqual(change['node'], '\u220f')

    def test_metadata_change_reported(self):
        before = doc(support.ch('x', 'variable'))
        before['metadata'] = {'title': 'Old'}
        after = doc(support.ch('x', 'variable'))
        after['metadata'] = {'title': 'New'}
        change = diff_ast(before, after, semantic=False)['changes'][0]
        self.assertEqual(change['path'], '/metadata/title')
        self.assertEqual(change['before'], 'Old')
        self.assertEqual(change['after'], 'New')


class ContainerPathTests(unittest.TestCase):
    def test_fraction_numerator_change(self):
        before = doc(support.frac([support.ch('1', 'number')], [support.ch('2', 'number')]))
        after = doc(support.frac([support.ch('9', 'number')], [support.ch('2', 'number')]))
        change = diff_ast(before, after)['changes'][0]
        self.assertEqual(change['op'], 'set')
        self.assertEqual(change['path'], '/children/0/slots/0/0/value')
        self.assertEqual((change['before'], change['after']), ('1', '9'))

    def test_insert_and_remove_children(self):
        before = doc(support.ch('x', 'variable'), support.ch('+', 'operator'))
        after = doc(support.ch('x', 'variable'), support.ch('+', 'operator'),
                    support.ch('1', 'number'))
        added = diff_ast(before, after)['changes']
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]['op'], 'add')
        self.assertEqual(added[0]['path'], '/children/2')
        self.assertEqual(added[0]['node']['value'], '1')

        removed = diff_ast(after, before)['changes']
        self.assertEqual(len(removed), 1)
        self.assertEqual(removed[0]['op'], 'remove')
        self.assertEqual(removed[0]['path'], '/children/2')

    def test_insert_in_middle_uses_alignment(self):
        before = doc(support.ch('x', 'variable'), support.ch('=', 'relation'), support.ch('1', 'number'))
        after = doc(support.ch('x', 'variable'), support.ch('=', 'relation'),
                    support.ch('+', 'operator'), support.ch('1', 'number'))
        changes = diff_ast(before, after)['changes']
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]['op'], 'add')
        self.assertEqual(changes[0]['path'], '/children/2')

    def test_multiple_sibling_changes_pair_by_type(self):
        before = doc(support.ch('x', 'variable'), support.ch('=', 'relation'), support.ch('y', 'variable'))
        after = doc(support.ch('a', 'variable'), support.ch('=', 'relation'), support.ch('b', 'variable'))
        changes = diff_ast(before, after)['changes']
        paths = sorted(c['path'] for c in changes)
        self.assertEqual(paths, ['/children/0/value', '/children/2/value'])

    def test_type_change_is_replace(self):
        before = doc(support.ch('x', 'variable'))
        after = doc(support.frac([support.ch('1', 'number')], [support.ch('2', 'number')]))
        change = diff_ast(before, after)['changes'][0]
        self.assertEqual(change['op'], 'replace')
        self.assertEqual(change['path'], '/children/0')
        self.assertEqual(change['before']['type'], 'char')
        self.assertEqual(change['after']['template'], 'frac')

    def test_unary_form_equal_semantically_but_replaced_canonically(self):
        base = [support.ch('x', 'variable')]
        dedicated = doc({'type': 'accent', 'slots': [base], 'props': {'kind': 'bar'}})
        templated = doc({'type': 'template', 'template': 'accent', 'slots': [base],
                         'props': {'kind': 'bar'}})
        self.assertTrue(diff_ast(dedicated, templated)['equal'])
        canonical = diff_ast(dedicated, templated, semantic=False)
        self.assertEqual(canonical['changes'][0]['op'], 'replace')
        self.assertEqual(canonical['changes'][0]['path'], '/children/0')

    def test_template_name_change_is_replace(self):
        before = doc({'type': 'template', 'template': 'sqrt', 'slots': [[support.ch('x', 'variable')]]})
        after = doc({'type': 'template', 'template': 'root', 'slots': [[support.ch('x', 'variable')]]})
        change = diff_ast(before, after)['changes'][0]
        self.assertEqual(change['op'], 'replace')
        self.assertEqual(change['path'], '/children/0')

    def test_matrix_cell_change(self):
        before = doc({'type': 'matrix', 'rows': [
            {'cells': [[support.ch('a', 'variable')], [support.ch('b', 'variable')]]},
            {'cells': [[support.ch('c', 'variable')], [support.ch('d', 'variable')]]},
        ], 'props': {'fence': 'paren'}})
        after = json.loads(json.dumps(before))
        after['children'][0]['rows'][1]['cells'][1][0]['value'] = 'z'
        change = diff_ast(before, after)['changes'][0]
        self.assertEqual(change['op'], 'set')
        self.assertEqual(change['path'], '/children/0/rows/1/cells/1/0/value')
        self.assertEqual(change['before'], 'd')
        self.assertEqual(change['after'], 'z')

    def test_matrix_row_and_column_changes(self):
        before = doc({'type': 'matrix', 'rows': [
            {'cells': [[support.ch('a', 'variable')], [support.ch('b', 'variable')]]},
        ], 'props': {}})
        after = json.loads(json.dumps(before))
        after['children'][0]['rows'][0]['cells'][0].append(support.ch('1', 'number'))
        change = diff_ast(before, after)['changes'][0]
        self.assertEqual(change['path'], '/children/0/rows/0/cells/0/1')
        self.assertEqual(change['op'], 'add')

        added_row = json.loads(json.dumps(before))
        added_row['children'][0]['rows'].append({'cells': [[support.ch('c', 'variable')]]})
        row_change = diff_ast(before, added_row)['changes'][0]
        self.assertEqual(row_change['op'], 'add')
        self.assertEqual(row_change['path'], '/children/0/rows/1')

    def test_pile_row_change(self):
        before = doc({'type': 'pile', 'rows': [
            [support.ch('x', 'variable'), support.ch('=', 'relation'), support.ch('1', 'number')],
            [support.ch('y', 'variable'), support.ch('=', 'relation'), support.ch('2', 'number')],
        ], 'props': {}})
        after = json.loads(json.dumps(before))
        after['children'][0]['rows'][1][2]['value'] = '7'
        change = diff_ast(before, after)['changes'][0]
        self.assertEqual(change['op'], 'set')
        self.assertEqual(change['path'], '/children/0/rows/1/2/value')

    def test_nested_slots_change(self):
        before = doc({'type': 'template', 'template': 'scripts',
                      'slots': [[support.ch('x', 'variable')], [support.ch('i', 'variable')], []],
                      'props': {'hasSub': True}})
        after = json.loads(json.dumps(before))
        after['children'][0]['slots'][2] = [support.ch('2', 'number')]
        change = diff_ast(before, after)['changes'][0]
        self.assertEqual(change['op'], 'add')
        self.assertEqual(change['path'], '/children/0/slots/2/0')


class HelpersTests(unittest.TestCase):
    def test_changed_paths(self):
        before = doc(support.ch('x', 'variable'), support.ch('=', 'relation'), support.ch('1', 'number'))
        after = doc(support.ch('x', 'variable'), support.ch('=', 'relation'), support.ch('2', 'number'))
        self.assertEqual(changed_paths(before, after), ['/children/2/value'])

    def test_report_is_json_serialisable(self):
        before = doc(support.frac([support.ch('1', 'number')], [support.ch('2', 'number')]))
        after = doc(support.frac([support.ch('1', 'number')], [support.ch('3', 'number')]))
        encoded = json.dumps(diff_ast(before, after), ensure_ascii=False)
        decoded = json.loads(encoded)
        self.assertEqual(decoded['counts']['set'], 1)
        self.assertFalse(decoded['equal'])

    def test_summary_counts(self):
        before = doc(support.ch('a', 'variable'), support.ch('b', 'variable'))
        after = doc(support.ch('a', 'variable'), support.ch('c', 'variable'), support.ch('d', 'variable'))
        result = diff_ast(before, after)
        self.assertEqual(result['count'], sum(result['counts'].values()))
        self.assertEqual(result['count'], len(result['changes']))

    def test_repository_example_diff(self):
        data = support.load_repo_json('tests', 'fixtures', 'chemistry-ast.json')
        if not data:
            self.skipTest('repository fixture not present')
        cases = list((data.get('cases') or {}).items())
        first_name, first = cases[0]
        _, second = cases[1]
        left = support.math_doc(first['ast'])
        right = support.math_doc(second['ast'])
        result = diff_ast(left, right)
        self.assertFalse(result['equal'])
        json.dumps(result, ensure_ascii=False)
        self.assertEqual(diff_ast(left, first['ast'])['equal'], True)


if __name__ == '__main__':
    unittest.main()
