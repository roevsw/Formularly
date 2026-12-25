"""Canonical form, validation and hashing."""
from __future__ import annotations

import hashlib
import json
import unittest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402
from astmerge import (
    AST_VERSION,
    canonical_hash,
    canonical_json,
    char,
    classify_role,
    create_math,
    iter_nodes,
    json_pointer,
    normalize_ast,
    normalize_node,
    pointer_parts,
    validate_ast,
)


class CanonicalJsonTests(unittest.TestCase):
    def test_sorted_keys_and_compact_separators(self):
        self.assertEqual(canonical_json({'b': 1, 'a': [2, 3]}), '{"a":[2,3],"b":1}')

    def test_scalars(self):
        self.assertEqual(canonical_json(None), 'null')
        self.assertEqual(canonical_json(True), 'true')
        self.assertEqual(canonical_json(False), 'false')
        self.assertEqual(canonical_json(1.0), '1')
        self.assertEqual(canonical_json(0.25), '0.25')
        self.assertEqual(canonical_json(-3.5), '-3.5')
        self.assertEqual(canonical_json(1e-07), '1e-7')
        self.assertEqual(canonical_json(1e21), '1e+21')

    def test_unicode_kept_readable(self):
        self.assertEqual(canonical_json({'x': 'αβ'}), '{"x":"αβ"}')

    def test_nested_matches_manual(self):
        value = {'z': [{'b': 1, 'a': 'x'}], 'a': False}
        self.assertEqual(canonical_json(value), '{"a":false,"z":[{"a":"x","b":1}]}')


class NormalizeTests(unittest.TestCase):
    def test_root_defaults(self):
        doc = normalize_ast({'type': 'math', 'children': [{'type': 'char', 'value': 'x'}]})
        self.assertEqual(doc['version'], AST_VERSION)
        self.assertEqual(doc['type'], 'math')
        self.assertEqual(doc['style'], 'display')
        self.assertEqual(doc['children'][0]['role'], 'variable')

    def test_inline_style_kept(self):
        doc = normalize_ast({'type': 'math', 'style': 'inline', 'children': []})
        self.assertEqual(doc['style'], 'inline')

    def test_unknown_style_falls_back_to_display(self):
        doc = normalize_ast({'type': 'math', 'style': 'weird', 'children': []})
        self.assertEqual(doc['style'], 'display')

    def test_bare_list_becomes_math(self):
        doc = normalize_ast(['x', '=', '1'])
        self.assertEqual(doc['type'], 'math')
        self.assertEqual([c['value'] for c in doc['children']], ['x', '=', '1'])

    def test_row_root_becomes_math(self):
        doc = normalize_ast({'type': 'row', 'children': [{'type': 'char', 'value': 'y'}]})
        self.assertEqual(doc['type'], 'math')
        self.assertEqual(doc['children'][0]['value'], 'y')

    def test_single_node_wrapped(self):
        doc = normalize_ast({'type': 'char', 'value': 'a'})
        self.assertEqual(doc['type'], 'math')
        self.assertEqual(len(doc['children']), 1)

    def test_none_becomes_empty(self):
        doc = normalize_ast(None)
        self.assertEqual(doc['children'], [])

    def test_falsy_children_dropped(self):
        doc = normalize_ast({'type': 'math', 'children': [
            None, '', 0, False, {'type': 'char', 'value': 'a'}]})
        self.assertEqual(len(doc['children']), 1)

    def test_string_node_becomes_char(self):
        node = normalize_node('q')
        self.assertEqual(node['type'], 'char')
        self.assertEqual(node['role'], 'variable')

    def test_list_node_becomes_row(self):
        node = normalize_node(['a', 'b'])
        self.assertEqual(node['type'], 'row')
        self.assertEqual([c['value'] for c in node['children']], ['a', 'b'])

    def test_char_alias_key(self):
        node = normalize_node({'type': 'char', 'char': 'β'})
        self.assertEqual(node['value'], 'β')
        self.assertEqual(node['role'], 'variable')

    def test_char_role_fallback(self):
        node = normalize_node({'type': 'char', 'value': '=', 'role': 'bogus'})
        self.assertEqual(node['role'], 'relation')

    def test_char_presentation_fields(self):
        node = normalize_node({'type': 'char', 'value': 'x', 'style': 'bold',
                               'color': '#f00', 'props': {'alignMark': True}})
        self.assertEqual(node['style'], 'bold')
        self.assertEqual(node['color'], '#f00')
        self.assertEqual(node['props'], {'alignMark': True})

    def test_empty_props_dropped_on_char(self):
        node = normalize_node({'type': 'char', 'value': 'x', 'props': {}})
        self.assertNotIn('props', node)

    def test_text_node(self):
        node = normalize_node({'type': 'text', 'text': 'if ', 'role': 'function', 'color': 'red'})
        self.assertEqual(node, {'type': 'text', 'text': 'if ', 'role': 'function', 'color': 'red'})

    def test_space_defaults_and_em_number(self):
        self.assertEqual(normalize_node({'type': 'space'}), {'type': 'space'})
        node = normalize_node({'type': 'space', 'width': 'custom', 'em': '0.3'})
        self.assertEqual(node['em'], 0.3)

    def test_template_defaults_name_and_slots(self):
        node = normalize_node({'type': 'template', 'slots': [[{'type': 'char', 'value': '1'}], 'bad']})
        self.assertEqual(node['template'], 'frac')
        self.assertEqual(len(node['slots']), 2)
        self.assertEqual(node['slots'][1], [])
        self.assertEqual(node['slots'][0][0]['value'], '1')
        self.assertEqual(node['props'], {})

    def test_template_color_kept(self):
        node = normalize_node({'type': 'template', 'template': 'sqrt', 'slots': [[]],
                               'props': {'index': False}, 'color': '#00f'})
        self.assertEqual(node['color'], '#00f')

    def test_matrix_rows_accept_arrays_and_dicts(self):
        node = normalize_node({'type': 'matrix', 'rows': [
            [[{'type': 'char', 'value': 'a'}], [{'type': 'char', 'value': 'b'}]],
            {'cells': [[{'type': 'char', 'value': 'c'}], [{'type': 'char', 'value': 'd'}]]},
        ], 'props': {'fence': 'bracket'}})
        self.assertEqual(node['rows'][0]['cells'][0][0]['value'], 'a')
        self.assertEqual(node['rows'][1]['cells'][1][0]['value'], 'd')
        self.assertEqual(node['props']['fence'], 'bracket')

    def test_matrix_top_level_align_preserved(self):
        node = normalize_node({'type': 'matrix', 'rows': [], 'align': 'l',
                               'colAligns': ['l', 'l'], 'color': 'blue'})
        self.assertEqual(node['align'], 'l')
        self.assertEqual(node['colAligns'], ['l', 'l'])
        self.assertEqual(node['color'], 'blue')

    def test_pile_rows(self):
        node = normalize_node({'type': 'pile', 'rows': [[{'type': 'char', 'value': '1'}], 'bad']})
        self.assertEqual(len(node['rows'][0]), 1)
        self.assertEqual(node['rows'][1], [])

    def test_unary_node_kind_and_props(self):
        node = normalize_node({'type': 'accent', 'slots': [[{'type': 'char', 'value': 'x'}]],
                               'kind': 'bar', 'props': {'kind': 'hat'}})
        self.assertEqual(node['type'], 'accent')
        self.assertEqual(node['kind'], 'bar')
        self.assertEqual(node['props'], {'kind': 'hat'})

    def test_opaque_nodes(self):
        node = normalize_node({'type': 'chem-structure', 'props': {'smiles': 'CCO'}, 'color': 'red'})
        self.assertEqual(node, {'type': 'chem-structure', 'props': {'smiles': 'CCO'}, 'color': 'red'})

    def test_unknown_node_becomes_quoted_char(self):
        raw = {'type': 'future-node', 'data': [1, 2]}
        node = normalize_node(raw)
        self.assertEqual(node['type'], 'char')
        self.assertEqual(node['value'], '?')
        self.assertEqual(node['props']['unknownNode'], raw)

    def test_idempotent(self):
        raw = {'type': 'math', 'children': [
            {'type': 'char', 'value': 'x'},
            {'type': 'template', 'template': 'frac', 'slots': [[{'type': 'char', 'value': '1'}]]},
        ]}
        once = normalize_ast(raw)
        twice = normalize_ast(once)
        self.assertEqual(once, twice)
        self.assertEqual(canonical_json(once), canonical_json(twice))

    def test_metadata_preserved_but_not_cloned_by_reference(self):
        meta = {'title': 'T', 'nested': {'a': 1}}
        doc = normalize_ast({'type': 'math', 'children': [], 'metadata': meta})
        meta['title'] = 'changed'
        self.assertEqual(doc['metadata']['title'], 'T')

    def test_create_math_helper(self):
        doc = create_math([char('x', 'variable')], style='inline', metadata={'k': 'v'})
        self.assertEqual(doc['style'], 'inline')
        self.assertEqual(doc['metadata'], {'k': 'v'})
        self.assertEqual(doc['children'][0]['value'], 'x')


class HashTests(unittest.TestCase):
    def test_hash_matches_sha256_of_canonical_json(self):
        doc = normalize_ast(['x', '=', '1'])
        expected = hashlib.sha256(canonical_json(doc).encode('utf-8')).hexdigest()
        self.assertEqual(canonical_hash(doc), expected)

    def test_key_order_and_shorthand_do_not_change_hash(self):
        a = {'children': [{'value': 'x', 'type': 'char', 'role': 'variable'}],
             'style': 'display', 'type': 'math', 'version': 1}
        b = ['x']
        self.assertEqual(canonical_hash(a), canonical_hash(b))

    def test_content_change_changes_hash(self):
        self.assertNotEqual(canonical_hash(['x']), canonical_hash(['y']))

    def test_hash_is_hex_64(self):
        digest = canonical_hash(['x'])
        self.assertEqual(len(digest), 64)
        int(digest, 16)


class RoleTests(unittest.TestCase):
    def test_roles(self):
        self.assertEqual(classify_role('x'), 'variable')
        self.assertEqual(classify_role('7'), 'number')
        self.assertEqual(classify_role('+'), 'operator')
        self.assertEqual(classify_role('−'), 'operator')
        self.assertEqual(classify_role('='), 'relation')
        self.assertEqual(classify_role('('), 'open')
        self.assertEqual(classify_role(')'), 'close')
        self.assertEqual(classify_role(','), 'punctuation')
        self.assertEqual(classify_role('α'), 'variable')
        self.assertEqual(classify_role('Ω'), 'variable')
        self.assertEqual(classify_role(' '), 'space')
        self.assertEqual(classify_role('∞'), 'symbol')
        self.assertEqual(classify_role(''), 'symbol')

    def test_digit_inside_value(self):
        self.assertEqual(classify_role('x2'), 'number')


class ValidateTests(unittest.TestCase):
    def test_valid_equation(self):
        doc = support.math_doc(
            support.ch('x', 'variable'),
            support.ch('=', 'relation'),
            support.frac([support.ch('1', 'number')], [support.ch('2', 'number')]),
        )
        report = validate_ast(doc)
        self.assertTrue(report['ok'])
        self.assertEqual(report['errors'], [])
        self.assertGreaterEqual(report['node_count'], 5)

    def test_root_checks(self):
        bad = validate_ast({'type': 'row', 'children': []})
        self.assertFalse(bad['ok'])
        self.assertTrue(any('root must be type' in e for e in bad['errors']))
        self.assertFalse(validate_ast([])['ok'])

    def test_unknown_type_and_bad_char(self):
        doc = support.math_doc({'type': 'mystery'}, {'type': 'char', 'value': 4, 'role': 'nope'})
        report = validate_ast(doc)
        self.assertFalse(report['ok'])
        joined = '\n'.join(report['errors'])
        self.assertIn('/children/0', joined)
        self.assertIn('unknown node type', joined)
        self.assertIn('/children/1: char.value must be a string', joined)
        self.assertIn('unknown role', joined)

    def test_template_slots_and_props(self):
        doc = support.math_doc({'type': 'template', 'template': 'frac', 'slots': 'bad', 'props': []})
        report = validate_ast(doc)
        joined = '\n'.join(report['errors'])
        self.assertIn('slots must be an array', joined)
        self.assertIn('template.props must be an object', joined)

    def test_matrix_report(self):
        doc = support.math_doc({'type': 'matrix', 'rows': [[['x']], {'cells': 'bad'}]})
        report = validate_ast(doc)
        self.assertFalse(report['ok'])
        self.assertTrue(any('/children/0/rows/1' in e for e in report['errors']))

    def test_empty_char_warning(self):
        report = validate_ast(support.math_doc(support.ch('', 'symbol')))
        self.assertTrue(report['ok'])
        self.assertTrue(any('empty char' in w for w in report['warnings']))

    def test_iter_nodes_paths(self):
        doc = support.math_doc(support.frac([support.ch('1')], [support.ch('2')]))
        paths = [json_pointer(path) for path, _ in iter_nodes(doc)]
        self.assertIn('/children/0/slots/0/0', paths)
        self.assertIn('/children/0/slots/1/0', paths)

    def test_pointer_helpers(self):
        self.assertEqual(json_pointer(['children', 0, 'slots', 1, 2]), '/children/0/slots/1/2')
        self.assertEqual(json_pointer(['a/b', 'c~d']), '/a~1b/c~0d')
        self.assertEqual(pointer_parts('/a~1b/c~0d'), ['a/b', 'c~d'])
        self.assertEqual(json_pointer([]), '')


class FixtureTests(unittest.TestCase):
    def test_repository_chemistry_asts_normalise_and_validate(self):
        data = support.load_repo_json('tests', 'fixtures', 'chemistry-ast.json')
        if not data:
            self.skipTest('repository fixture not present')
        cases = data.get('cases') or {}
        self.assertGreater(len(cases), 5)
        for name, case in cases.items():
            ast = case.get('ast')
            if not isinstance(ast, dict):
                continue
            doc = normalize_ast(ast)
            self.assertEqual(doc, normalize_ast(doc), name)
            report = validate_ast({'type': 'math', 'children': [ast]})
            self.assertTrue(report['ok'], f'{name}: {report["errors"]}')
            self.assertTrue(canonical_hash(doc))

    def test_repository_example_eqe_ast(self):
        path = support.repo_file('examples', 'quadratic-formula.eqe')
        if not path.exists():
            self.skipTest('example file not present')
        wrapper = json.loads(path.read_text(encoding='utf-8'))
        ast = normalize_ast(wrapper['ast'])
        self.assertEqual(ast['type'], 'math')
        self.assertTrue(validate_ast(ast)['ok'])
        self.assertEqual(ast, normalize_ast(ast))


if __name__ == '__main__':
    unittest.main()
