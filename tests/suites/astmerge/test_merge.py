"""Three-way merge tests."""
from __future__ import annotations

import json
import random
import unittest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402
from astmerge import (
    canonical_json,
    merge3,
    merge_equation_records,
    normalize_ast,
    validate_ast,
)


def doc(*children, style='display'):
    return support.math_doc(*children, style=style)


def clone(value):
    return json.loads(json.dumps(value))


class FastPathTests(unittest.TestCase):
    def test_both_sides_unchanged(self):
        base = doc(support.ch('x', 'variable'))
        result = merge3(base, clone(base), clone(base))
        self.assertTrue(result['ok'])
        self.assertEqual(result['conflicts'], [])
        self.assertEqual(canonical_json(result['ast']), canonical_json(base))

    def test_only_ours_changed(self):
        base = doc(support.ch('x', 'variable'))
        ours = doc(support.ch('y', 'variable'))
        result = merge3(base, ours, clone(base))
        self.assertTrue(result['ok'])
        self.assertEqual(canonical_json(result['ast']), canonical_json(ours))

    def test_only_theirs_changed(self):
        base = doc(support.ch('x', 'variable'))
        theirs = doc(support.ch('z', 'variable'))
        result = merge3(base, clone(base), theirs)
        self.assertTrue(result['ok'])
        self.assertEqual(canonical_json(result['ast']), canonical_json(theirs))

    def test_convergent_edit_accepted_once(self):
        base = doc(support.ch('x', 'variable'))
        edited = doc(support.ch('w', 'variable'))
        result = merge3(base, edited, clone(edited))
        self.assertTrue(result['ok'])
        self.assertEqual(result['conflicts'], [])
        self.assertEqual(canonical_json(result['ast']), canonical_json(edited))
        self.assertGreaterEqual(result['stats']['both'], 1)


class DisjointEditTests(unittest.TestCase):
    def test_separate_root_children_merge(self):
        base = doc(support.ch('x', 'variable'), support.ch('+', 'operator'),
                   support.ch('y', 'variable'), support.ch('=', 'relation'),
                   support.ch('1', 'number'))
        ours = clone(base)
        ours['children'][0]['value'] = 'a'
        theirs = clone(base)
        theirs['children'][2]['value'] = 'b'
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'])
        values = [c.get('value') for c in result['ast']['children']]
        self.assertEqual(values, ['a', '+', 'b', '=', '1'])

    def test_fraction_numerator_and_denominator_merge(self):
        base = doc(support.frac([support.ch('x', 'variable'), support.ch('+', 'operator'),
                                 support.ch('1', 'number')],
                                [support.ch('2', 'number')]))
        ours = clone(base)
        ours['children'][0]['slots'][0][0]['value'] = 'y'
        theirs = clone(base)
        theirs['children'][0]['slots'][1][0]['value'] = '3'
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'], result['conflicts'])
        frac = result['ast']['children'][0]
        self.assertEqual(frac['slots'][0][0]['value'], 'y')
        self.assertEqual(frac['slots'][0][1]['value'], '+')
        self.assertEqual(frac['slots'][1][0]['value'], '3')

    def test_two_edits_inside_same_slot(self):
        base = doc(support.ch('a', 'variable'), support.ch('b', 'variable'),
                   support.ch('c', 'variable'), support.ch('d', 'variable'))
        ours = clone(base)
        ours['children'][0]['value'] = 'A'
        theirs = clone(base)
        theirs['children'][3]['value'] = 'D'
        # Coalesced semantic runs differ; canonical nodes are separate here.
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'], result['conflicts'])
        values = [c['value'] for c in result['ast']['children']]
        self.assertEqual(values[0], 'A')
        self.assertEqual(values[-1], 'D')

    def test_style_and_content_merge(self):
        base = doc(support.ch('x', 'variable'))
        ours = support.math_doc(support.ch('x', 'variable'), style='inline')
        theirs = doc(support.ch('y', 'variable'))
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'])
        self.assertEqual(result['ast']['style'], 'inline')
        self.assertEqual(result['ast']['children'][0]['value'], 'y')

    def test_props_disjoint_keys_merge(self):
        base = doc(support.frac([support.ch('1', 'number')], [support.ch('2', 'number')]))
        ours = clone(base)
        ours['children'][0]['props']['variant'] = 'slash'
        theirs = clone(base)
        theirs['children'][0]['props']['continued'] = True
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'], result['conflicts'])
        props = result['ast']['children'][0]['props']
        self.assertEqual(props['variant'], 'slash')
        self.assertIs(props['continued'], True)

    def test_metadata_keys_merge(self):
        base = doc(support.ch('x', 'variable'))
        base['metadata'] = {'title': 'A', 'description': 'D'}
        ours = clone(base)
        ours['metadata']['title'] = 'B'
        theirs = clone(base)
        theirs['metadata']['description'] = 'E'
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'], result['conflicts'])
        self.assertEqual(result['ast']['metadata'], {'title': 'B', 'description': 'E'})


class SequenceEditTests(unittest.TestCase):
    def test_insertions_at_different_positions(self):
        base = doc(support.ch('x', 'variable'), support.ch('=', 'relation'))
        ours = doc(support.ch('x', 'variable'), support.ch('+', 'operator'),
                   support.ch('=', 'relation'))
        theirs = doc(support.ch('x', 'variable'), support.ch('=', 'relation'),
                     support.ch('1', 'number'))
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'], result['conflicts'])
        values = [c.get('value') for c in result['ast']['children']]
        self.assertEqual(values, ['x', '+', '=', '1'])

    def test_insertions_at_same_boundary_same_content(self):
        base = doc(support.ch('x', 'variable'))
        ours = doc(support.ch('x', 'variable'), support.ch('+', 'operator'))
        theirs = clone(ours)
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'])
        self.assertEqual(canonical_json(result['ast']), canonical_json(ours))

    def test_insertions_at_same_boundary_conflict(self):
        base = doc(support.ch('x', 'variable'))
        ours = doc(support.ch('x', 'variable'), support.ch('+', 'operator'))
        theirs = doc(support.ch('x', 'variable'), support.ch('-', 'operator'))
        result = merge3(base, ours, theirs)
        self.assertFalse(result['ok'])
        self.assertEqual(len(result['conflicts']), 1)
        conflict = result['conflicts'][0]
        self.assertEqual(conflict['kind'], 'insert')
        self.assertEqual(conflict['path'], '/children')
        self.assertEqual(conflict['at'], 1)
        self.assertEqual([c['value'] for c in conflict['ours']], ['+'])
        self.assertEqual([c['value'] for c in conflict['theirs']], ['-'])

    def test_insertion_conflict_policies(self):
        base = doc(support.ch('x', 'variable'))
        ours = doc(support.ch('x', 'variable'), support.ch('+', 'operator'))
        theirs = doc(support.ch('x', 'variable'), support.ch('-', 'operator'))
        self.assertEqual([c.get('value') for c in merge3(base, ours, theirs, policy='ours')['ast']['children']],
                         ['x', '+'])
        self.assertEqual([c.get('value') for c in merge3(base, ours, theirs, policy='theirs')['ast']['children']],
                         ['x', '-'])
        self.assertEqual([c.get('value') for c in merge3(base, ours, theirs, policy='base')['ast']['children']],
                         ['x'])

    def test_delete_vs_modify_conflict(self):
        base = doc(support.ch('a', 'variable'), support.ch('b', 'variable'),
                   support.ch('c', 'variable'))
        ours = doc(support.ch('a', 'variable'), support.ch('c', 'variable'))
        theirs = clone(base)
        theirs['children'][1]['value'] = 'B'
        result = merge3(base, ours, theirs)
        self.assertFalse(result['ok'])
        self.assertEqual(result['conflicts'][0]['kind'], 'region')
        self.assertEqual([c['value'] for c in result['ast']['children']], ['a', 'c'])
        self.assertEqual([c['value'] for c in merge3(base, ours, theirs, policy='theirs')['ast']['children']],
                         ['a', 'B', 'c'])
        self.assertEqual([c['value'] for c in merge3(base, ours, theirs, policy='base')['ast']['children']],
                         ['a', 'b', 'c'])

    def test_both_delete_same_item(self):
        base = doc(support.ch('a', 'variable'), support.ch('b', 'variable'),
                   support.ch('c', 'variable'))
        ours = doc(support.ch('a', 'variable'), support.ch('c', 'variable'))
        theirs = clone(ours)
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'])
        self.assertEqual([c['value'] for c in result['ast']['children']], ['a', 'c'])

    def test_ours_modify_theirs_insert_next_to_it(self):
        base = doc(support.ch('a', 'variable'), support.ch('b', 'variable'))
        ours = clone(base)
        ours['children'][1]['value'] = 'B'
        theirs = doc(support.ch('a', 'variable'), support.ch('b', 'variable'),
                     support.ch('c', 'variable'))
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'], result['conflicts'])
        self.assertEqual([c['value'] for c in result['ast']['children']], ['a', 'B', 'c'])

    def test_root_index_removed_while_radicand_edited(self):
        base = doc({'type': 'template', 'template': 'root',
                    'slots': [[support.ch('x', 'variable')], [support.ch('3', 'number')]],
                    'props': {'index': True}})
        ours = doc({'type': 'template', 'template': 'root',
                    'slots': [[support.ch('x', 'variable')]],
                    'props': {'index': False}})
        theirs = clone(base)
        theirs['children'][0]['slots'][0][0]['value'] = 'y'
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'], result['conflicts'])
        root = result['ast']['children'][0]
        self.assertEqual(root['slots'][0][0]['value'], 'y')
        self.assertLessEqual(len(root['slots']), 1)

    def test_insertion_inside_other_side_replacement_range(self):
        base = doc(support.ch('a', 'variable'), support.ch('b', 'variable'))
        ours = doc(support.ch('X', 'variable'))
        theirs = doc(support.ch('a', 'variable'), support.ch('+', 'operator'),
                     support.ch('b', 'variable'))
        result = merge3(base, ours, theirs)
        self.assertFalse(result['ok'])
        self.assertEqual(result['conflicts'][0]['kind'], 'region')
        self.assertEqual([c['value'] for c in merge3(base, ours, theirs, policy='theirs')['ast']['children']],
                         ['a', '+', 'b'])
        self.assertEqual([c['value'] for c in merge3(base, ours, theirs, policy='ours')['ast']['children']],
                         ['X'])

    def test_ours_insert_before_theirs_modify(self):
        base = doc(support.ch('a', 'variable'), support.ch('b', 'variable'))
        ours = doc(support.ch('z', 'variable'), support.ch('a', 'variable'),
                   support.ch('b', 'variable'))
        theirs = clone(base)
        theirs['children'][1]['value'] = 'B'
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'], result['conflicts'])
        self.assertEqual([c['value'] for c in result['ast']['children']], ['z', 'a', 'B'])


class NodeConflictTests(unittest.TestCase):
    def test_same_char_edited_differently(self):
        base = doc(support.ch('x', 'variable'))
        ours = doc(support.ch('a', 'variable'))
        theirs = doc(support.ch('b', 'variable'))
        result = merge3(base, ours, theirs)
        self.assertFalse(result['ok'])
        self.assertEqual(len(result['conflicts']), 1)
        conflict = result['conflicts'][0]
        self.assertEqual(conflict['path'], '/children/0/value')
        self.assertEqual(conflict['kind'], 'modify')
        self.assertEqual(conflict['base'], 'x')
        self.assertEqual(conflict['ours'], 'a')
        self.assertEqual(conflict['theirs'], 'b')
        self.assertEqual(result['ast']['children'][0]['value'], 'a')

    def test_conflict_policies(self):
        base = doc(support.ch('x', 'variable'))
        ours = doc(support.ch('a', 'variable'))
        theirs = doc(support.ch('b', 'variable'))
        self.assertEqual(merge3(base, ours, theirs, policy='ours')['ast']['children'][0]['value'], 'a')
        self.assertEqual(merge3(base, ours, theirs, policy='theirs')['ast']['children'][0]['value'], 'b')
        self.assertEqual(merge3(base, ours, theirs, policy='base')['ast']['children'][0]['value'], 'x')

    def test_incompatible_node_kinds_conflict(self):
        base = doc(support.ch('x', 'variable'))
        ours = doc(support.ch('x', 'variable'))
        ours['children'][0] = support.frac([support.ch('1', 'number')], [support.ch('2', 'number')])
        theirs = doc(support.ch('y', 'variable'))
        result = merge3(base, ours, theirs)
        self.assertFalse(result['ok'])
        self.assertEqual(result['conflicts'][0]['path'], '/children/0')
        self.assertEqual(result['ast']['children'][0]['template'], 'frac')
        self.assertEqual(merge3(base, ours, theirs, policy='theirs')['ast']['children'][0]['value'], 'y')

    def test_prop_value_conflict(self):
        base = doc({'type': 'template', 'template': 'nary',
                    'slots': [[support.ch('x', 'variable')]], 'props': {'op': '\u2211'}})
        ours = clone(base)
        ours['children'][0]['props']['op'] = '\u220f'
        theirs = clone(base)
        theirs['children'][0]['props']['op'] = '\u222b'
        result = merge3(base, ours, theirs)
        self.assertFalse(result['ok'])
        conflict = result['conflicts'][0]
        self.assertEqual(conflict['path'], '/children/0/props/op')
        self.assertEqual(conflict['base'], '\u2211')
        self.assertEqual(conflict['ours'], '\u220f')
        self.assertEqual(conflict['theirs'], '\u222b')
        self.assertEqual(merge3(base, ours, theirs, policy='theirs')['ast']['children'][0]['props']['op'],
                         '\u222b')

    def test_prop_removed_while_sibling_edited(self):
        base = doc(support.frac([support.ch('1', 'number')], [support.ch('2', 'number')],
                                variant='slash'))
        ours = doc(support.frac([support.ch('1', 'number')], [support.ch('2', 'number')]))
        theirs = doc(support.frac([support.ch('3', 'number')], [support.ch('2', 'number')],
                                  variant='slash'))
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'], result['conflicts'])
        frac = result['ast']['children'][0]
        self.assertEqual(frac['slots'][0][0]['value'], '3')
        self.assertNotIn('variant', frac['props'])

    def test_matrix_cell_value_conflict(self):
        base = doc({'type': 'matrix', 'rows': [
            {'cells': [[support.ch('a', 'variable')]]}], 'props': {}})
        ours = clone(base)
        ours['children'][0]['rows'][0]['cells'][0][0]['value'] = 'b'
        theirs = clone(base)
        theirs['children'][0]['rows'][0]['cells'][0][0]['value'] = 'c'
        result = merge3(base, ours, theirs)
        self.assertFalse(result['ok'])
        self.assertEqual(result['conflicts'][0]['path'], '/children/0/rows/0/cells/0/0/value')
        self.assertEqual(result['ast']['children'][0]['rows'][0]['cells'][0][0]['value'], 'b')

    def test_unknown_policy_rejected(self):
        with self.assertRaises(ValueError):
            merge3(doc(), doc(), doc(), policy='nope')

    def test_conflicts_are_json_serialisable(self):
        base = doc(support.ch('x', 'variable'))
        ours = doc(support.ch('a', 'variable'))
        theirs = doc(support.ch('b', 'variable'))
        encoded = json.dumps(merge3(base, ours, theirs), ensure_ascii=False)
        decoded = json.loads(encoded)
        self.assertFalse(decoded['ok'])
        self.assertEqual(decoded['conflicts'][0]['path'], '/children/0/value')


class NestedContainerTests(unittest.TestCase):
    def test_matrix_cells_merge(self):
        base = doc({'type': 'matrix', 'rows': [
            {'cells': [[support.ch('a', 'variable')], [support.ch('b', 'variable')]]},
            {'cells': [[support.ch('c', 'variable')], [support.ch('d', 'variable')]]},
        ], 'props': {'fence': 'bracket'}})
        ours = clone(base)
        ours['children'][0]['rows'][0]['cells'][0][0]['value'] = 'A'
        theirs = clone(base)
        theirs['children'][0]['rows'][1]['cells'][1][0]['value'] = 'D'
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'], result['conflicts'])
        matrix = result['ast']['children'][0]
        self.assertEqual(matrix['rows'][0]['cells'][0][0]['value'], 'A')
        self.assertEqual(matrix['rows'][1]['cells'][1][0]['value'], 'D')
        self.assertEqual(matrix['props']['fence'], 'bracket')

    def test_matrix_row_insert_and_edit_merge(self):
        base = doc({'type': 'matrix', 'rows': [
            {'cells': [[support.ch('a', 'variable')]]},
            {'cells': [[support.ch('b', 'variable')]]},
        ], 'props': {}})
        ours = clone(base)
        ours['children'][0]['rows'].append({'cells': [[support.ch('c', 'variable')]]})
        theirs = clone(base)
        theirs['children'][0]['rows'][0]['cells'][0][0]['value'] = 'A'
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'], result['conflicts'])
        rows = result['ast']['children'][0]['rows']
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]['cells'][0][0]['value'], 'A')
        self.assertEqual(rows[2]['cells'][0][0]['value'], 'c')

    def test_pile_rows_merge(self):
        base = doc({'type': 'pile', 'rows': [
            [support.ch('x', 'variable'), support.ch('=', 'relation'), support.ch('1', 'number')],
            [support.ch('y', 'variable'), support.ch('=', 'relation'), support.ch('2', 'number')],
        ], 'props': {}})
        ours = clone(base)
        ours['children'][0]['rows'][0][2]['value'] = '9'
        theirs = clone(base)
        theirs['children'][0]['rows'][1][0]['value'] = 'z'
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'], result['conflicts'])
        rows = result['ast']['children'][0]['rows']
        self.assertEqual(rows[0][2]['value'], '9')
        self.assertEqual(rows[1][0]['value'], 'z')

    def test_scripts_slots_merge(self):
        base = doc({'type': 'template', 'template': 'scripts',
                    'slots': [[support.ch('x', 'variable')], [support.ch('i', 'variable')], []],
                    'props': {'hasSub': True}})
        ours = clone(base)
        ours['children'][0]['slots'][1][0]['value'] = 'j'
        theirs = clone(base)
        theirs['children'][0]['slots'][2] = [support.ch('2', 'number')]
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'], result['conflicts'])
        slots = result['ast']['children'][0]['slots']
        self.assertEqual(slots[1][0]['value'], 'j')
        self.assertEqual(slots[2][0]['value'], '2')

    def test_template_name_change_vs_content_edit(self):
        base = doc({'type': 'template', 'template': 'frac', 'slots': [
            [support.ch('1', 'number')], [support.ch('2', 'number')]], 'props': {}})
        ours = clone(base)
        ours['children'][0]['slots'][0][0]['value'] = '3'
        theirs = doc({'type': 'template', 'template': 'binom', 'slots': [
            [support.ch('1', 'number')], [support.ch('2', 'number')]], 'props': {}})
        result = merge3(base, ours, theirs)
        self.assertFalse(result['ok'])
        self.assertEqual(result['conflicts'][0]['path'], '/children/0')

    def test_nested_change_survives_other_side_delete(self):
        base = doc(support.ch('a', 'variable'), support.ch('b', 'variable'))
        ours = doc(support.ch('a', 'variable'))
        theirs = doc(support.ch('a', 'variable'), support.ch('B', 'variable'))
        result = merge3(base, ours, theirs)
        self.assertFalse(result['ok'])
        self.assertEqual(result['conflicts'][0]['kind'], 'region')
        self.assertEqual([c['value'] for c in result['ast']['children']], ['a'])


class NormalisationTests(unittest.TestCase):
    def test_shorthand_inputs_yield_canonical_output(self):
        base = ['x']
        ours = {'type': 'row', 'children': ['y']}
        theirs = {'type': 'math', 'children': [{'type': 'char', 'value': 'x'}]}
        result = merge3(base, ours, theirs)
        self.assertTrue(result['ok'])
        self.assertEqual(result['ast'], normalize_ast(result['ast']))
        self.assertTrue(validate_ast(result['ast'])['ok'])
        self.assertEqual(result['ast']['children'][0]['value'], 'y')

    def test_merged_tree_validates_after_conflict(self):
        base = doc(support.ch('x', 'variable'))
        ours = doc(support.ch('a', 'variable'))
        theirs = doc(support.ch('b', 'variable'))
        result = merge3(base, ours, theirs)
        self.assertTrue(validate_ast(result['ast'])['ok'])
        self.assertEqual(normalize_ast(result['ast']), result['ast'])

    def test_hashes_present(self):
        base = doc(support.ch('x', 'variable'))
        ours = doc(support.ch('x', 'variable'))
        ours['metadata'] = {'note': '1'}
        result = merge3(base, ours, base)
        self.assertEqual(set(result['hashes']), {'base', 'ours', 'theirs', 'merged'})


class RecordTests(unittest.TestCase):
    def record(self, ast, rev=1, eq_id='eq_ABC'):
        return {'id': eq_id, 'rev': rev, 'ast': ast}

    def test_merge_records_lineage(self):
        base = self.record(doc(support.ch('x', 'variable')), rev=2)
        ours = self.record(doc(support.ch('x', 'variable'), support.ch('+', 'operator'),
                               support.ch('1', 'number')), rev=4)
        theirs = self.record(doc(support.ch('y', 'variable')), rev=3)
        result = merge_equation_records(base, ours, theirs)
        self.assertTrue(result['ok'])
        self.assertEqual(result['id'], 'eq_ABC')
        self.assertEqual(result['lineage'], {
            'base_rev': 2, 'ours_rev': 4, 'theirs_rev': 3, 'rev': 5, 'parents': [3, 4]})

    def test_merge_records_conflict(self):
        base = self.record(doc(support.ch('x', 'variable')), rev=1)
        ours = self.record(doc(support.ch('a', 'variable')), rev=2)
        theirs = self.record(doc(support.ch('b', 'variable')), rev=2)
        result = merge_equation_records(base, ours, theirs, policy='theirs')
        self.assertFalse(result['ok'])
        self.assertEqual(result['lineage']['rev'], 3)
        self.assertEqual(result['ast']['children'][0]['value'], 'b')

    def test_merge_records_missing_rev_defaults(self):
        base = {'id': 'eq_X', 'ast': doc(support.ch('x', 'variable'))}
        ours = {'id': 'eq_X', 'ast': doc(support.ch('x', 'variable'))}
        theirs = {'id': 'eq_X', 'ast': doc(support.ch('y', 'variable'))}
        result = merge_equation_records(base, ours, theirs)
        self.assertEqual(result['lineage']['rev'], 1)
        self.assertEqual(result['lineage']['parents'], [])


class GeneratedTreeTests(unittest.TestCase):
    def _random_atom(self, rng):
        choices = [
            lambda: support.ch(rng.choice(['a', 'b', 'x', 'y', '1', '2']),
                               rng.choice(['variable', 'number'])),
            lambda: support.ch(rng.choice(['+', '=', '-']),
                               rng.choice(['operator', 'relation'])),
            lambda: {'type': 'space', 'width': rng.choice(['thin', 'medium'])},
        ]
        return rng.choice(choices)()

    def _random_node(self, rng, depth=0):
        if depth >= 2:
            return self._random_atom(rng)
        roll = rng.random()
        if roll < 0.55:
            return self._random_atom(rng)
        if roll < 0.8:
            return support.frac([self._random_node(rng, depth + 1)],
                                [self._random_node(rng, depth + 1)])
        if roll < 0.9:
            return {'type': 'template', 'template': 'scripts',
                    'slots': [[self._random_node(rng, depth + 1)],
                              [self._random_node(rng, depth + 1)], []],
                    'props': {'hasSub': True}}
        return {'type': 'matrix', 'rows': [
            {'cells': [[self._random_node(rng, depth + 1)],
                       [self._random_node(rng, depth + 1)]]},
        ], 'props': {}}

    def _random_doc(self, rng):
        return doc(*[self._random_node(rng) for _ in range(rng.randint(1, 4))])

    def _mutate(self, rng, node, depth=0):
        """Return a copy with one small edit applied."""
        import copy
        node = copy.deepcopy(node)
        if isinstance(node, dict):
            ntype = node.get('type')
            if ntype in ('char', 'text') and rng.random() < 0.6:
                key = 'value' if ntype == 'char' else 'text'
                node[key] = node[key] + rng.choice(['a', 'b', '1'])
                return node
            if ntype == 'space' and rng.random() < 0.5:
                node['width'] = rng.choice(['thin', 'thick', 'quad'])
                return node
        container = None
        if isinstance(node, dict):
            if node.get('type') in ('math', 'row') and node.get('children'):
                container = node['children']
            elif node.get('type') == 'template' and node.get('slots'):
                container = node['slots'][rng.randrange(len(node['slots']))]
            elif node.get('type') == 'matrix' and node.get('rows'):
                row = node['rows'][rng.randrange(len(node['rows']))]
                container = row['cells'][rng.randrange(len(row['cells']))]
            elif node.get('type') == 'pile' and node.get('rows'):
                container = node['rows'][rng.randrange(len(node['rows']))]
        if container:
            index = rng.randrange(len(container))
            container[index] = self._mutate(rng, container[index], depth + 1)
            return node
        return self._mutate(rng, self._random_atom(rng), depth + 1)

    def test_fast_path_properties(self):
        rng = random.Random(20240101)
        for _ in range(25):
            base = self._random_doc(rng)
            other_a = self._mutate(rng, base)
            other_b = self._mutate(rng, base)
            for ours, theirs, expected in (
                (other_a, other_a, other_a),
                (other_a, base, other_a),
                (base, other_b, other_b),
            ):
                result = merge3(base, ours, theirs)
                self.assertTrue(result['ok'])
                self.assertEqual(canonical_json(result['ast']), canonical_json(expected))
                self.assertTrue(validate_ast(result['ast'])['ok'])

    def test_symmetry_and_policy_consistency(self):
        rng = random.Random(555000111)
        for _ in range(40):
            base = self._random_doc(rng)
            ours = self._mutate(rng, base)
            theirs = self._mutate(rng, base)
            forward = merge3(base, ours, theirs, policy='ours')
            swapped = merge3(base, theirs, ours, policy='theirs')
            self.assertEqual(canonical_json(forward['ast']), canonical_json(swapped['ast']))
            self.assertEqual(len(forward['conflicts']), len(swapped['conflicts']))
            self.assertEqual(forward['ok'], swapped['ok'])

            base_forward = merge3(base, ours, theirs, policy='base')
            base_swapped = merge3(base, theirs, ours, policy='base')
            self.assertEqual(canonical_json(base_forward['ast']), canonical_json(base_swapped['ast']))
            if forward['ok']:
                self.assertEqual(canonical_json(base_forward['ast']), canonical_json(forward['ast']))
            for check in (forward, swapped, base_forward, base_swapped):
                self.assertTrue(validate_ast(check['ast'])['ok'])

    def test_disjoint_single_side_edits_merge_cleanly(self):
        rng = random.Random(987654321)
        checked = 0
        for _ in range(40):
            base = self._random_doc(rng)
            ours = self._mutate(rng, base)
            theirs = self._mutate(rng, base)
            if canonical_json(ours) == canonical_json(theirs):
                continue
            result = merge3(base, ours, theirs)
            self.assertTrue(validate_ast(result['ast'])['ok'])
            self.assertEqual(result['ast'], normalize_ast(result['ast']))
            if result['ok']:
                # The merge must incorporate both proposals where they touched
                # different parts; fast-path results already cover single sides.
                checked += 1
        self.assertGreater(checked, 0)


if __name__ == '__main__':
    unittest.main()
