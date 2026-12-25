"""Semantic normalisation and equivalence."""
from __future__ import annotations

import json
import unittest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402
from astmerge import (
    canonical_hash,
    canonical_json,
    normalize_ast,
    semantic_form,
    semantic_hash,
    semantically_equal,
)


def doc(*children, style='display'):
    return support.math_doc(*children, style=style)


class FormattingEquivalenceTests(unittest.TestCase):
    def test_colour_does_not_change_semantics(self):
        plain = doc(support.ch('x', 'variable'))
        coloured = doc(support.ch('x', 'variable', color='#ff0000'))
        self.assertTrue(semantically_equal(plain, coloured))
        self.assertNotEqual(canonical_hash(plain), canonical_hash(coloured))

    def test_math_style_is_part_of_the_equation(self):
        plain = doc(support.ch('x', 'variable'))
        bold = doc(support.ch('x', 'variable', style='bold'))
        self.assertFalse(semantically_equal(plain, bold))
        self.assertNotEqual(semantic_hash(plain), semantic_hash(bold))

    def test_template_colour_and_box_paint_ignored(self):
        plain = doc({'type': 'box', 'slots': [[support.ch('x', 'variable')]], 'props': {'shape': 'rect'}})
        painted = doc({'type': 'box', 'slots': [[support.ch('x', 'variable')]],
                       'props': {'shape': 'rect', 'fill': '#fff', 'stroke': '#000'},
                       'color': '#123456'})
        self.assertTrue(semantically_equal(plain, painted))

    def test_display_style_ignored_by_default(self):
        display = doc(support.ch('x', 'variable'), style='display')
        inline = doc(support.ch('x', 'variable'), style='inline')
        self.assertTrue(semantically_equal(display, inline))
        self.assertFalse(semantically_equal(display, inline, include_style=True))

    def test_metadata_and_schema_version_ignored(self):
        a = doc(support.ch('x', 'variable'))
        a['metadata'] = {'title': 'One', 'created': '2024-01-01'}
        b = doc(support.ch('x', 'variable'))
        b['version'] = 1
        self.assertTrue(semantically_equal(a, b))

    def test_presentation_props_on_opaque_nodes_ignored(self):
        a = doc({'type': 'chem-structure', 'props': {'smiles': 'CCO'}})
        b = doc({'type': 'chem-structure', 'props': {'smiles': 'CCO', 'stroke': '#000'}})
        self.assertTrue(semantically_equal(a, b))


class ShorthandEquivalenceTests(unittest.TestCase):
    def test_row_wrappers_flattened(self):
        flat = doc(support.ch('a', 'variable'), support.ch('+', 'operator'), support.ch('b', 'variable'))
        wrapped = doc({'type': 'row', 'children': [
            support.ch('a', 'variable'),
            {'type': 'row', 'children': [support.ch('+', 'operator'), support.ch('b', 'variable')]},
        ]})
        self.assertTrue(semantically_equal(flat, wrapped))

    def test_empty_row_and_empty_children_ignored(self):
        a = doc(support.ch('x', 'variable'))
        b = doc({'type': 'row', 'children': []}, support.ch('x', 'variable'), support.ch('', 'symbol'))
        self.assertTrue(semantically_equal(a, b))
        self.assertTrue(semantically_equal(doc(), doc({'type': 'row', 'children': []})))

    def test_split_and_merged_char_runs(self):
        merged = doc(support.ch('abc', 'variable'))
        split = doc(support.ch('a', 'variable'), support.ch('b', 'variable'), support.ch('c', 'variable'))
        self.assertTrue(semantically_equal(merged, split))

    def test_split_char_runs_differ_when_role_differs(self):
        merged = doc(support.ch('ab', 'variable'))
        mixed = doc(support.ch('a', 'variable'), support.ch('b', 'text'))
        self.assertFalse(semantically_equal(merged, mixed))

    def test_text_runs_merge_and_split(self):
        a = doc({'type': 'text', 'text': 'if', 'role': 'text'})
        b = doc({'type': 'text', 'text': 'i', 'role': 'text'}, {'type': 'text', 'text': 'f', 'role': 'text'})
        self.assertTrue(semantically_equal(a, b))
        c = doc({'type': 'text', 'text': 'if', 'role': 'function'})
        self.assertFalse(semantically_equal(a, c))

    def test_whitespace_char_equals_custom_space(self):
        a = doc(support.ch(' ', 'space'))
        b = doc({'type': 'space', 'width': 'custom', 'em': 0.25})
        self.assertTrue(semantically_equal(a, b))

    def test_named_space_equals_custom_fraction(self):
        a = doc({'type': 'space', 'width': 'thin'})
        b = doc({'type': 'space', 'width': 'custom', 'em': 3 / 18})
        self.assertTrue(semantically_equal(a, b))

    def test_consecutive_spaces_coalesce(self):
        a = doc({'type': 'space', 'width': 'thin'}, {'type': 'space', 'width': 'thin'})
        b = doc({'type': 'space', 'width': 'custom', 'em': 6 / 18})
        self.assertTrue(semantically_equal(a, b))

    def test_missing_space_width_is_thin(self):
        self.assertTrue(semantically_equal(doc({'type': 'space'}), doc({'type': 'space', 'width': 'thin'})))

    def test_negative_space_clamps_to_zero_suppressor(self):
        a = doc({'type': 'space', 'width': 'custom', 'em': -0.5})
        b = doc({'type': 'space', 'width': 'negthin'})
        self.assertTrue(semantically_equal(a, b))

    def test_hyphen_and_minus_equal_in_math_role(self):
        hyphen = doc(support.ch('a', 'variable'), support.ch('-', 'operator'), support.ch('b', 'variable'))
        minus = doc(support.ch('a', 'variable'), support.ch('\u2212', 'operator'), support.ch('b', 'variable'))
        self.assertTrue(semantically_equal(hyphen, minus))

    def test_hyphen_in_text_role_stays_distinct(self):
        hyphen = doc(support.ch('-', 'text'))
        minus = doc(support.ch('\u2212', 'text'))
        self.assertFalse(semantically_equal(hyphen, minus))

    def test_unicode_nfc_normalisation(self):
        composed = doc(support.ch('\u00e9', 'variable'))
        decomposed = doc(support.ch('e\u0301', 'variable'))
        self.assertTrue(semantically_equal(composed, decomposed))
        self.assertNotEqual(canonical_hash(composed), canonical_hash(decomposed))


class DefaultEquivalenceTests(unittest.TestCase):
    def test_fraction_default_variant(self):
        a = doc(support.frac([support.ch('1', 'number')], [support.ch('2', 'number')]))
        b = doc(support.frac([support.ch('1', 'number')], [support.ch('2', 'number')], variant='bar'))
        self.assertTrue(semantically_equal(a, b))

    def test_extra_unused_slots_are_ignored(self):
        a = doc(support.frac([support.ch('1', 'number')], [support.ch('2', 'number')]))
        b = doc({'type': 'template', 'template': 'frac', 'slots': [
            [support.ch('1', 'number')], [support.ch('2', 'number')],
            [support.ch('9', 'number')]], 'props': {}})
        self.assertTrue(semantically_equal(a, b))
        normal = doc({'type': 'template', 'template': 'scripts',
                      'slots': [[support.ch('x', 'variable')], [support.ch('i', 'variable')]],
                      'props': {}})
        padded = doc({'type': 'template', 'template': 'scripts',
                      'slots': [[support.ch('x', 'variable')], [support.ch('i', 'variable')],
                                [], [support.ch('z', 'variable')]],
                      'props': {}})
        self.assertTrue(semantically_equal(normal, padded))

    def test_fraction_variant_is_meaningful(self):
        a = doc(support.frac([support.ch('1', 'number')], [support.ch('2', 'number')]))
        b = doc(support.frac([support.ch('1', 'number')], [support.ch('2', 'number')], variant='slash'))
        self.assertFalse(semantically_equal(a, b))

    def test_accent_default_kind(self):
        base = [support.ch('x', 'variable')]
        a = doc({'type': 'template', 'template': 'accent', 'slots': [base], 'props': {}})
        b = doc({'type': 'template', 'template': 'accent', 'slots': [base], 'props': {'kind': 'hat'}})
        self.assertTrue(semantically_equal(a, b))

    def test_accent_kind_meaningful(self):
        base = [support.ch('x', 'variable')]
        a = doc({'type': 'template', 'template': 'accent', 'slots': [base], 'props': {'kind': 'bar'}})
        b = doc({'type': 'template', 'template': 'accent', 'slots': [base], 'props': {'kind': 'hat'}})
        self.assertFalse(semantically_equal(a, b))

    def test_fence_default_delimiters(self):
        body = [support.ch('x', 'variable')]
        a = doc({'type': 'template', 'template': 'fence', 'slots': [body], 'props': {}})
        b = doc({'type': 'template', 'template': 'fence', 'slots': [body],
                 'props': {'left': '(', 'right': ')', 'middle': '|'}})
        self.assertTrue(semantically_equal(a, b))

    def test_fence_delimiters_meaningful(self):
        body = [support.ch('x', 'variable')]
        a = doc({'type': 'template', 'template': 'fence', 'slots': [body], 'props': {'left': '[', 'right': ']'}})
        b = doc({'type': 'template', 'template': 'fence', 'slots': [body], 'props': {}})
        self.assertFalse(semantically_equal(a, b))

    def test_fence_extra_empty_segment_is_meaningful(self):
        body = [support.ch('x', 'variable')]
        one = doc({'type': 'template', 'template': 'fence', 'slots': [body], 'props': {}})
        two = doc({'type': 'template', 'template': 'fence', 'slots': [body, []], 'props': {}})
        self.assertFalse(semantically_equal(one, two))

    def test_scripts_editor_hints_dropped(self):
        base = [support.ch('x', 'variable')]
        sub = [support.ch('i', 'variable')]
        a = doc({'type': 'template', 'template': 'scripts', 'slots': [base, sub],
                 'props': {'hasSub': True, 'hasSup': False}})
        b = doc({'type': 'template', 'template': 'scripts', 'slots': [base, sub, []],
                 'props': {'hasSub': True, 'hasSup': False, 'pre': False, 'tensor': False}})
        self.assertTrue(semantically_equal(a, b))

    def test_scripts_pre_true_not_default(self):
        base = [support.ch('x', 'variable')]
        sub = [support.ch('i', 'variable')]
        normal = doc({'type': 'template', 'template': 'scripts', 'slots': [base, sub], 'props': {}})
        pre = doc({'type': 'template', 'template': 'scripts', 'slots': [base, sub], 'props': {'pre': True}})
        self.assertFalse(semantically_equal(normal, pre))

    def test_scripts_tensor_inferred_from_five_slots(self):
        slots = [[support.ch('T', 'variable')], [support.ch('i', 'variable')],
                 [support.ch('j', 'variable')], [], []]
        a = doc({'type': 'template', 'template': 'scripts', 'slots': slots,
                 'props': {'pre': True, 'tensor': True}})
        b = doc({'type': 'template', 'template': 'scripts', 'slots': slots,
                 'props': {'pre': True}})
        self.assertTrue(semantically_equal(a, b))

    def test_root_index_carried_by_slot(self):
        rad = [support.ch('x', 'variable')]
        idx = [support.ch('3', 'number')]
        a = doc({'type': 'template', 'template': 'root', 'slots': [rad, idx], 'props': {'index': True}})
        b = doc({'type': 'template', 'template': 'root', 'slots': [rad, idx], 'props': {}})
        self.assertTrue(semantically_equal(a, b))

    def test_nary_defaults(self):
        body = [support.ch('x', 'variable')]
        a = doc({'type': 'template', 'template': 'nary', 'slots': [body], 'props': {}})
        b = doc({'type': 'template', 'template': 'nary', 'slots': [body],
                 'props': {'op': '\u2211', 'limits': 'auto', 'integral': False, 'operatorText': False}})
        self.assertTrue(semantically_equal(a, b))

    def test_nary_operator_change_is_meaningful(self):
        body = [support.ch('x', 'variable')]
        a = doc({'type': 'template', 'template': 'nary', 'slots': [body], 'props': {'op': '\u2211'}})
        b = doc({'type': 'template', 'template': 'nary', 'slots': [body], 'props': {'op': '\u220f'}})
        self.assertFalse(semantically_equal(a, b))

    def test_matrix_gap_defaults(self):
        rows = [[[support.ch('a', 'variable')]]]
        a = doc({'type': 'matrix', 'rows': rows, 'props': {}})
        b = doc({'type': 'matrix', 'rows': rows, 'props': {'colGap': 0.42, 'rowGap': 0.24, 'align': 'c'}})
        self.assertTrue(semantically_equal(a, b))

    def test_matrix_uniform_col_aligns_equals_align(self):
        rows = [[[support.ch('a', 'variable')], [support.ch('b', 'variable')]]]
        a = doc({'type': 'matrix', 'rows': rows, 'props': {'align': 'l'}})
        b = doc({'type': 'matrix', 'rows': rows, 'props': {'colAligns': ['l', 'l']}})
        self.assertTrue(semantically_equal(a, b))

    def test_matrix_non_uniform_col_aligns_meaningful(self):
        rows = [[[support.ch('a', 'variable')], [support.ch('b', 'variable')]]]
        a = doc({'type': 'matrix', 'rows': rows, 'props': {'colAligns': ['l', 'r']}})
        b = doc({'type': 'matrix', 'rows': rows, 'props': {'colAligns': ['l', 'l']}})
        self.assertFalse(semantically_equal(a, b))

    def test_matrix_ragged_rows_padded(self):
        a = doc({'type': 'matrix', 'rows': [
            {'cells': [[support.ch('a', 'variable')], [support.ch('b', 'variable')]]},
            {'cells': [[support.ch('c', 'variable')]]},
        ], 'props': {}})
        b = doc({'type': 'matrix', 'rows': [
            {'cells': [[support.ch('a', 'variable')], [support.ch('b', 'variable')]]},
            {'cells': [[support.ch('c', 'variable')], []]},
        ], 'props': {}})
        self.assertTrue(semantically_equal(a, b))

    def test_pile_default_align(self):
        rows = [[support.ch('x', 'variable')]]
        a = doc({'type': 'pile', 'rows': rows, 'props': {}})
        b = doc({'type': 'pile', 'rows': rows, 'props': {'align': 'c'}, 'align': 'c'})
        self.assertTrue(semantically_equal(a, b))
        c = doc({'type': 'pile', 'rows': rows, 'props': {}, 'align': 'l'})
        self.assertFalse(semantically_equal(a, c))


class UnaryFormTests(unittest.TestCase):
    def test_accent_dedicated_and_template_forms_equal(self):
        base = [support.ch('x', 'variable')]
        dedicated = doc({'type': 'accent', 'slots': [base], 'props': {'kind': 'bar'}, 'kind': 'bar'})
        templated = doc({'type': 'template', 'template': 'accent', 'slots': [base], 'props': {'kind': 'bar'}})
        self.assertTrue(semantically_equal(dedicated, templated))

    def test_dedicated_kind_folded_into_props(self):
        base = [support.ch('x', 'variable')]
        dedicated = doc({'type': 'accent', 'slots': [base], 'props': {}, 'kind': 'bar'})
        templated = doc({'type': 'template', 'template': 'accent', 'slots': [base], 'props': {'kind': 'bar'}})
        self.assertTrue(semantically_equal(dedicated, templated))

    def test_fence_arrow_box_strike_overunder_forms_equal(self):
        body = [support.ch('x', 'variable')]
        pairs = [
            ({'type': 'fence', 'slots': [body], 'props': {'left': '[', 'right': ']'}},
             {'type': 'template', 'template': 'fence', 'slots': [body], 'props': {'left': '[', 'right': ']'}}),
            ({'type': 'arrow', 'slots': [[], body], 'props': {'kind': 'mapsto'}},
             {'type': 'template', 'template': 'arrow', 'slots': [[], body], 'props': {'kind': 'mapsto'}}),
            ({'type': 'box', 'slots': [body], 'props': {'shape': 'rounded'}},
             {'type': 'template', 'template': 'box', 'slots': [body], 'props': {'shape': 'rounded'}}),
            ({'type': 'strike', 'slots': [body], 'props': {'kind': 'cross'}},
             {'type': 'template', 'template': 'strike', 'slots': [body], 'props': {'kind': 'cross'}}),
            ({'type': 'overunder', 'slots': [body, [support.ch('n', 'variable')]], 'props': {'kind': 'overbrace'}},
             {'type': 'template', 'template': 'overunder', 'slots': [body, [support.ch('n', 'variable')]],
              'props': {'kind': 'overbrace'}}),
        ]
        for left, right in pairs:
            self.assertTrue(semantically_equal(doc(left), doc(right)), left['type'])

    def test_box_and_strike_defaults(self):
        body = [support.ch('x', 'variable')]
        self.assertTrue(semantically_equal(
            doc({'type': 'box', 'slots': [body], 'props': {}}),
            doc({'type': 'box', 'slots': [body], 'props': {'shape': 'rect', 'fill': 'transparent'}})))
        self.assertTrue(semantically_equal(
            doc({'type': 'strike', 'slots': [body], 'props': {}}),
            doc({'type': 'strike', 'slots': [body], 'props': {'kind': 'single'}})))


class SemanticDifferenceTests(unittest.TestCase):
    def test_value_role_and_character_changes_differ(self):
        self.assertFalse(semantically_equal(doc(support.ch('x', 'variable')), doc(support.ch('y', 'variable'))))
        self.assertFalse(semantically_equal(doc(support.ch('x', 'variable')), doc(support.ch('x', 'text'))))
        self.assertFalse(semantically_equal(doc(support.ch('1', 'number')), doc(support.ch('2', 'number'))))

    def test_nested_change_detected(self):
        a = doc(support.frac([support.ch('1', 'number')], [support.ch('2', 'number')]))
        b = doc(support.frac([support.ch('1', 'number')], [support.ch('3', 'number')]))
        self.assertFalse(semantically_equal(a, b))
        self.assertNotEqual(semantic_hash(a), semantic_hash(b))

    def test_chemistry_payloads_are_semantic(self):
        a = doc({'type': 'chem-structure', 'props': {'smiles': 'CCO'}})
        b = doc({'type': 'chem-structure', 'props': {'smiles': 'CCN'}})
        self.assertFalse(semantically_equal(a, b))
        c = doc({'type': 'orbital', 'props': {'config': '1s2 2s2'}})
        d = doc({'type': 'orbital', 'props': {'config': '1s2 2s3'}})
        self.assertFalse(semantically_equal(c, d))

    def test_alignment_mark_is_semantic(self):
        a = doc(support.ch('x', 'variable'))
        b = doc(support.ch('x', 'variable', props={'alignMark': True}))
        self.assertFalse(semantically_equal(a, b))


class FormPropertiesTests(unittest.TestCase):
    def test_form_is_json_serialisable_and_idempotent(self):
        sample = doc(
            support.ch('x', 'variable', color='#f00'),
            support.frac([support.ch('1', 'number')], [support.ch('2', 'number')], variant='bar'),
            {'type': 'space', 'width': 'thin'},
            {'type': 'space', 'width': 'thin'},
        )
        form = semantic_form(sample)
        text = json.dumps(form, ensure_ascii=False)
        self.assertIn('"type":"math"', text.replace(' ', ''))
        self.assertEqual(semantic_form(form), form)
        self.assertEqual(semantic_hash(sample), semantic_hash(form))

    def test_semantic_form_has_no_metadata_or_version(self):
        sample = doc(support.ch('x', 'variable'))
        sample['metadata'] = {'title': 'T'}
        form = semantic_form(sample)
        self.assertNotIn('metadata', form)
        self.assertNotIn('version', form)

    def test_hash_changes_with_content_not_colour(self):
        base = doc(support.ch('x', 'variable'))
        coloured = doc(support.ch('x', 'variable', color='blue'))
        other = doc(support.ch('y', 'variable'))
        self.assertEqual(semantic_hash(base), semantic_hash(coloured))
        self.assertNotEqual(semantic_hash(base), semantic_hash(other))


if __name__ == '__main__':
    unittest.main()
