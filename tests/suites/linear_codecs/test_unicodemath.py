"""Tests for the Word UnicodeMath codec (unicodemath.py)."""
from __future__ import annotations

import json
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import linear_common as C  # noqa: E402
import unicodemath as U  # noqa: E402

ch = C.char


def M(*nodes):
    return C.math(list(nodes))


def um(doc):
    return U.to_unicodemath(doc)


class UnicodeMathSerializeTests(unittest.TestCase):
    def test_fractions(self):
        self.assertEqual(um(M(C.frac([ch('a')], [ch('b')]))), 'a/b')
        self.assertEqual(um(M(C.frac([ch('a'), ch('+'), ch('b')], [ch('c')]))), '(a+b)/c')
        self.assertEqual(um(M(C.frac([C.frac([ch('a')], [ch('b')])], [ch('c')]))), '(a/b)/c')
        self.assertEqual(um(M(C.frac([ch('a')], [ch('b'), ch('+'), ch('c')]))), 'a/(b+c)')

    def test_radicals(self):
        self.assertEqual(um(M(C.sqrt([ch('x'), ch('+'), ch('1')]))), '√(x+1)')
        self.assertEqual(um(M(C.sqrt([ch('x')], [ch('3')]))), '√(3&x)')

    def test_scripts(self):
        self.assertEqual(um(M(C.scripts([ch('x')], [ch('i')], [ch('2')]))), 'x_i^2')
        self.assertEqual(um(M(C.scripts([ch('x')], [ch('i')], []))), 'x_i')
        self.assertEqual(um(M(C.scripts([ch('x')], [], [ch('2')]))), 'x^2')
        self.assertEqual(um(M(C.scripts([ch('a')], [ch('1')], [ch('2')]))), 'a_1^2')
        self.assertEqual(um(M(C.scripts([ch('x')], [ch('i'), ch('j')], []))), 'x_ij')
        fence = C.fence('(', ')', [ch('a'), ch('+'), ch('b')])
        self.assertEqual(um(M(C.scripts([fence], [ch('i')], [ch('2')]))), '(a+b)_i^2')

    def test_prescripts_and_tensor(self):
        pre = C.template('scripts', [[ch('F')], [ch('1')], [ch('2')]],
                         {'pre': True, 'hasSub': True, 'hasSup': True})
        self.assertEqual(um(M(pre)), '(_1^2)F')
        tensor = C.template('scripts', [[ch('F')], [ch('a')], [ch('b')], [ch('c')], [ch('d')]],
                            {'pre': True, 'tensor': True, 'hasSub': True, 'hasSup': True})
        self.assertEqual(um(M(tensor)), '(_a^b)F_c^d')

    def test_nary(self):
        self.assertEqual(um(M(C.nary('∑', [ch('k')], [ch('k'), ch('='), ch('1')], [ch('n')]))),
                         '∑_(k=1)^n k')
        body = [ch('f'), C.fence('(', ')', [ch('x')]), ch('d'), ch('x')]
        self.assertEqual(um(M(C.nary('∫', body, [ch('0')], [ch('1')], {'integral': True}))), '∫_0^1 f(x)dx')
        compound = C.nary('∑', [ch('k'), ch('+'), ch('1')], [ch('k'), ch('='), ch('1')], [ch('n')])
        self.assertEqual(um(M(compound)), '∑_(k=1)^n〖k+1〗')

    def test_delimiters(self):
        self.assertEqual(um(M(C.fence('(', ')', [ch('a'), ch('+'), ch('b')]))), '(a+b)')
        self.assertEqual(um(M(C.fence('[', ']', [ch('x')]))), '[x]')
        self.assertEqual(um(M(C.fence('|', '|', [ch('x')]))), '|x|')
        self.assertEqual(um(M(C.fence('', '', [ch('x')]))), '├x┤')
        multi = C.template('fence', [[ch('a')], [ch('b')]], {'left': '{', 'right': '}', 'middle': '|'})
        self.assertEqual(um(M(multi)), '{a│b}')

    def test_accents_and_overunder(self):
        self.assertEqual(um(M(C.accent('hat', [ch('x')]))), '\\hat(x)')
        self.assertEqual(um(M(C.accent('vec', [ch('v')]))), '\\vec(v)')
        self.assertEqual(um(M(C.accent('bar', [ch('x'), ch('y')]))), '\\bar(xy)')
        self.assertEqual(um(M(C.overunder('overline', [ch('A'), ch('B')]))), '\\overbar(AB)')
        self.assertEqual(um(M(C.overunder('underline', [ch('A')]))), '\\underbar(A)')
        self.assertEqual(um(M(C.overunder('overbrace', [ch('a'), ch('+'), ch('b')], [ch('n')]))),
                         '\\overbrace(a+b)^(n)')
        self.assertEqual(um(M(C.overunder('underbrace', [ch('a')], [ch('n')]))), '\\underbrace(a)_(n)')
        self.assertEqual(um(M(C.overunder('overset', [ch('=')], [ch('f')]))), '=┴(f)')
        self.assertEqual(um(M(C.overunder('underset', [ch('=')], [ch('f')]))), '=┬(f)')

    def test_matrices(self):
        rows = [[[ch('a')], [ch('b')]], [[ch('c')], [ch('d')]]]
        self.assertEqual(um(M(C.matrix(rows, fence='paren'))), '\\pmatrix(a&b@c&d)')
        self.assertEqual(um(M(C.matrix(rows, fence=None))), '\\matrix(a&b@c&d)')
        self.assertEqual(um(M(C.matrix(rows, fence='bracket'))), '\\bmatrix(a&b@c&d)')
        cases = C.matrix(rows, fence='braceLeft', align='l', env='cases')
        self.assertEqual(um(M(cases)), '\\cases(a&b@c&d)')
        aligned = C.matrix([[[ch('x')], [ch('='), ch('2')]], [[ch('y')], [ch('='), ch('3')]]],
                           fence=None, align='al', env='aligned')
        self.assertEqual(um(M(aligned)), '\\eqarray(x&=2@y&=3)')

    def test_text_functions_symbols(self):
        self.assertEqual(um(M(C.text('rate'), ch('='), C.frac([C.text('distance')], [C.text('time')]))),
                         '"rate"="distance"/"time"')
        self.assertEqual(um(M(C.text('sin', 'function'), ch('x'))), 'sin x')
        self.assertEqual(um(M(ch('α'), ch('+'), ch('β'), ch('='), ch('∞'))), 'α+β=∞')
        self.assertEqual(um(M(C.text('sin', 'function'), ch('x'))), 'sin x')
        self.assertEqual(um(M(C.char('v', 'vector'), ch('='), ch('x'))), '𝐯=x')

    def test_boxes_strikes_binom_space_prime(self):
        self.assertEqual(um(M(C.box('rect', [ch('E'), ch('='), ch('m'), ch('c')]))), '\\rect(E=mc)')
        self.assertEqual(um(M(C.strike('single', [ch('x')]))), '\\rect(16&x)')
        self.assertEqual(um(M(C.strike('cross', [ch('x')]))), '\\rect(64&x)')
        self.assertEqual(um(M(C.strike('double', [ch('x')]))), '\\rect(192&x)')
        self.assertEqual(um(M(C.binom([ch('n')], [ch('k')]))), '(n¦k)')
        self.assertEqual(um(M(ch('a'), C.space('thin'), ch('b'))), 'a\u2009b')
        self.assertEqual(um(M(ch('a'), C.space('quad'), ch('b'))), 'a\u2003b')
        self.assertEqual(um(M(C.scripts([ch('x')], [], [ch('′', 'symbol')]))), "x'")

    def test_arrow(self):
        self.assertEqual(um(M(C.arrow('rightarrow', [ch('f')], [ch('g')]))), '→^f_g')
        self.assertEqual(um(M(C.arrow('Rightarrow', [ch('p')], []))), '⇒^p')

    def test_bare_inputs_and_style(self):
        self.assertEqual(um([ch('x')]), 'x')
        self.assertEqual(um(ch('x')), 'x')
        inline = U.from_unicodemath('x+1', style='inline')
        self.assertEqual(inline['style'], 'inline')
        self.assertEqual(inline['version'], 1)
        self.assertEqual(inline['type'], 'math')


class UnicodeMathParseTests(unittest.TestCase):
    def assert_ast(self, source, expected):
        parsed = U.from_unicodemath(source)
        self.assertTrue(C.ast_equal(parsed, expected, keep_layout=False),
                        msg='%r -> %s' % (source, json.dumps(C.canonical_ast(parsed, keep_layout=False), ensure_ascii=False)))

    def test_fractions_and_scripts(self):
        self.assert_ast('a/b', M(C.frac([ch('a')], [ch('b')])))
        self.assert_ast('(a+b)/(c-d)', M(C.frac([ch('a'), ch('+'), ch('b')], [ch('c'), ch('-'), ch('d')])))
        self.assert_ast('a/b/c', M(C.frac([C.frac([ch('a')], [ch('b')])], [ch('c')])))
        self.assert_ast('x_1^2', M(C.scripts([ch('x')], [ch('1')], [ch('2')])))
        self.assert_ast('x^2_1', M(C.scripts([ch('x')], [ch('1')], [ch('2')])))
        self.assert_ast('a_b_c', M(C.scripts([ch('a')], [C.scripts([ch('b')], [ch('c')], [])], [])))
        self.assert_ast('a^b^c', M(C.scripts([ch('a')], [], [C.scripts([ch('b')], [], [ch('c')])])))
        self.assert_ast('x_(n+1)', M(C.scripts([ch('x')], [ch('n'), ch('+'), ch('1')], [])))
        self.assert_ast('x_-1', M(C.scripts([ch('x')], [ch('-'), ch('1')], [])))
        self.assert_ast('(_1^2)F_1', M(C.template('scripts', [[ch('F')], [ch('1')], [ch('2')], [ch('1')], []],
                                                    {'pre': True, 'tensor': True, 'hasSub': True, 'hasSup': True})))

    def test_radicals_and_nary(self):
        self.assert_ast('√(x+1)', M(C.sqrt([ch('x'), ch('+'), ch('1')])))
        self.assert_ast('√x', M(C.sqrt([ch('x')])))
        self.assert_ast('√(3&x)', M(C.sqrt([ch('x')], [ch('3')])))
        self.assert_ast('∑_(k=1)^n k^2', M(C.nary('∑', [C.scripts([ch('k')], [], [ch('2')])],
                                                 [ch('k'), ch('='), ch('1')], [ch('n')])))
        self.assert_ast('∫_0^1 f(x)dx',
                        M(C.nary('∫', [ch('f'), C.fence('(', ')', [ch('x')]), ch('d'), ch('x')],
                                 [ch('0')], [ch('1')], {'integral': True, 'limits': 'scripts'})))
        self.assert_ast('∏_(i=1)^n〖a_i+b〗',
                        M(C.nary('∏', [C.scripts([ch('a')], [ch('i')], []), ch('+'), ch('b')],
                                 [ch('i'), ch('='), ch('1')], [ch('n')])))

    def test_delimiters_and_matrices(self):
        self.assert_ast('(a+b)', M(C.fence('(', ')', [ch('a'), ch('+'), ch('b')])))
        self.assert_ast('|x|', M(C.fence('|', '|', [ch('x')])))
        self.assert_ast('{a│b}', M(C.template('fence', [[ch('a')], [ch('b')]], {'left': '{', 'right': '}', 'middle': '|'})))
        rows = [[[ch('a')], [ch('b')]], [[ch('c')], [ch('d')]]]
        self.assert_ast('\\matrix(a&b@c&d)', M(C.matrix(rows, fence=None)))
        self.assert_ast('\\pmatrix(a&b@c&d)', M(C.matrix(rows, fence='paren')))
        self.assert_ast('\\bmatrix(a&b@c&d)', M(C.matrix(rows, fence='bracket')))
        self.assert_ast('\\cases(x&y@z&w)', M(C.matrix([[[ch('x')], [ch('y')]], [[ch('z')], [ch('w')]]],
                                                       fence='braceLeft', align='l', env='cases')))
        self.assert_ast('\\eqarray(a@b)', M(C.pile([[ch('a')], [ch('b')]], align='c')))
        self.assert_ast('\\eqarray(x&=2@y&=3)',
                        M(C.matrix([[[ch('x')], [ch('='), ch('2')]], [[ch('y')], [ch('='), ch('3')]]],
                                   fence=None, align='al', env='aligned')))

    def test_accents_boxes_and_text(self):
        self.assert_ast('\\hat(x)', M(C.accent('hat', [ch('x')])))
        self.assert_ast('\\vec(v)', M(C.accent('vec', [ch('v')])))
        self.assert_ast('x\u0302', M(C.accent('hat', [ch('x')])))
        self.assert_ast('\\overbar(AB)', M(C.overunder('overline', [ch('A'), ch('B')])))
        self.assert_ast('\\underbar(AB)', M(C.overunder('underline', [ch('A'), ch('B')])))
        self.assert_ast('\\overbrace(a+b)^(n)', M(C.overunder('overbrace', [ch('a'), ch('+'), ch('b')], [ch('n')])))
        self.assert_ast('\\rect(E=mc^2)', M(C.box('rect', [ch('E'), ch('='), ch('m'), C.scripts([ch('c')], [], [ch('2')])])))
        self.assert_ast('\\rect(16&x)', M(C.strike('single', [ch('x')])))
        self.assert_ast('"rate"="distance"/"time"',
                        M(C.text('rate'), ch('='), C.frac([C.text('distance')], [C.text('time')])))
        self.assert_ast('"a\\"b"', M(C.text('a"b')))

    def test_primes_unicode_scripts_and_functions(self):
        self.assert_ast("x'", M(C.scripts([ch('x')], [], [ch('′', 'symbol')])))
        self.assert_ast("x''", M(C.scripts([ch('x')], [], [ch('′', 'symbol'), ch('′', 'symbol')])))
        self.assert_ast('x²+H₂O', M(C.scripts([ch('x')], [], [ch('2')]), ch('+'),
                                     C.scripts([ch('H')], [ch('2')], []), ch('O')))
        self.assert_ast('sin x', M(C.text('sin', 'function'), ch('x')))
        self.assert_ast('lim_(n→∞) a_n',
                        M(C.nary('lim', [C.scripts([ch('a')], [ch('n')], [])], [ch('n'), ch('→'), ch('∞')], [],
                                 {'limits': 'abovebelow', 'operatorText': True})))
        self.assert_ast('lim\u00a0sup_(n) a_n',
                        M(C.nary('lim sup', [C.scripts([ch('a')], [ch('n')], [])], [ch('n')], [],
                                 {'limits': 'abovebelow', 'operatorText': True})))

    def test_binomial_arrow_style(self):
        self.assert_ast('(n¦k)', M(C.binom([ch('n')], [ch('k')])))
        self.assert_ast('n⒞k', M(C.binom([ch('n')], [ch('k')])))
        self.assert_ast('→^f_g', M(C.arrow('rightarrow', [ch('f')], [ch('g')])))
        self.assert_ast('𝐯+𝒜', M(C.char('v', 'vector'), ch('+'), C.char('A', 'script')))
        self.assert_ast('\\mathbf(v)', M(C.char('v', 'vector')))

    def test_left_right_and_grouping(self):
        self.assert_ast('\\left( x \\right)', M(C.fence('(', ')', [ch('x')])))
        self.assert_ast('〖a+b〗c', M(ch('a'), ch('+'), ch('b'), ch('c')))
        self.assert_ast('\\begin a+b \\end', M(ch('a'), ch('+'), ch('b')))

    def test_unknown_control_word_round_trips(self):
        doc = U.from_unicodemath('\\foo+x')
        self.assertEqual(um(doc), '\\foo+x')
        self.assertEqual(doc['children'][0]['props']['unknownUnicodeMath'], '\\foo')
        with self.assertRaises(U.UnicodeMathError):
            U.from_unicodemath('\\foo+x', strict=True)

    def test_split_equation_number(self):
        self.assertEqual(U.split_equation_number('E=mc^2#(30)'), ('E=mc^2', '(30)'))
        self.assertEqual(U.split_equation_number('"#"' + '#(1)'), ('"#"', '(1)'))
        self.assertEqual(U.split_equation_number('a+b'), ('a+b', ''))


class UnicodeMathRoundTripTests(unittest.TestCase):
    def check_roundtrip(self, ast, *, keep_layout=False):
        text = U.to_unicodemath(ast)
        parsed = U.from_unicodemath(text)
        self.assertEqual(U.to_unicodemath(parsed), text)
        self.assertTrue(C.ast_equal(ast, parsed, keep_layout=keep_layout),
                        msg='%s -> %s' % (text, json.dumps(C.canonical_ast(parsed, keep_layout=keep_layout), ensure_ascii=False)))
        return text

    def test_curated_roundtrip(self):
        fence = lambda body: C.fence('(', ')', body)
        fixtures = [
            M(C.frac([ch('a')], [ch('b')])),
            M(C.frac([ch('a'), ch('+'), ch('b')], [ch('c')])),
            M(C.sqrt([ch('x'), ch('+'), ch('1')])),
            M(C.sqrt([ch('x')], [ch('3')])),
            M(C.scripts([ch('x')], [ch('i')], [ch('2')])),
            M(C.scripts([fence([ch('a'), ch('+'), ch('b')])], [ch('i')], [ch('2')])),
            M(C.nary('∑', [C.scripts([ch('k')], [], [ch('2')])], [ch('k'), ch('='), ch('1')], [ch('n')])),
            M(C.nary('∫', [ch('f'), fence([ch('x')]), ch('d'), ch('x')], [ch('0')], [ch('1')], {'integral': True})),
            M(C.fence('[', ']', [ch('x'), ch(',') , ch('y')])),
            M(C.fence('|', '|', [ch('x')])),
            M(C.accent('hat', [ch('x')]), ch('+'), C.accent('vec', [ch('v')]), ch('+'), C.accent('tilde', [ch('z')])),
            M(C.overunder('overline', [ch('A'), ch('B')])),
            M(C.overunder('overbrace', [ch('a'), ch('+'), ch('b')], [ch('n')])),
            M(C.overunder('underbrace', [ch('a')], [ch('n')])),
            M(C.matrix([[[ch('a')], [ch('b')]], [[ch('c')], [ch('d')]]], fence='paren')),
            M(C.matrix([[[ch('a')], [ch('b')]], [[ch('c')], [ch('d')]]], fence=None)),
            M(C.matrix([[[ch('x')], [ch('y')]], [[ch('z')], [ch('w')]]], fence='braceLeft', align='l', env='cases')),
            M(C.matrix([[[ch('x')], [ch('='), ch('2')]], [[ch('y')], [ch('='), ch('3')]]], fence=None, align='al', env='aligned')),
            M(C.binom([ch('n')], [ch('k')])),
            M(C.text('rate'), ch('='), C.frac([C.text('distance')], [C.text('time')])),
            M(C.text('sin', 'function'), ch('x')),
            M(ch('α'), ch('+'), ch('β'), ch('='), ch('∞')),
            M(C.char('v', 'vector'), ch('='), ch('x')),
            M(C.template('scripts', [[ch('F')], [ch('1')], [ch('2')]], {'pre': True, 'hasSub': True, 'hasSup': True})),
            M(C.template('scripts', [[ch('F')], [ch('a')], [ch('b')], [ch('c')], [ch('d')]],
                         {'pre': True, 'tensor': True, 'hasSub': True, 'hasSup': True})),
            M(C.arrow('rightarrow', [ch('f')], [ch('g')])),
            M(C.box('rect', [ch('E'), ch('='), ch('m'), ch('c')])),
            M(C.strike('single', [ch('x')])),
            M(C.scripts([ch('x')], [], [ch('′', 'symbol')])),
            M(ch('a'), C.space('thin'), ch('b')),
        ]
        for ast in fixtures:
            with self.subTest(text=U.to_unicodemath(ast)):
                self.check_roundtrip(ast)

    def test_extended_fixed_point(self):
        docs = [
            'x^2+1', '∑_(i=1)^n i', '∫_0^1 f(x)dx', '√(x^2+y^2)', 'a/(b+c)',
            r'\pmatrix(1&0@0&1)', r'\cases(x&"if "x≥0@-x&"if "x<0)', r'\eqarray(x&=1@y&=2)',
            r'\hat(x)+\bar(y)+\vec(z)', r'\overbar(xy)+\underbar(z)',
            r'\overbrace(a+b)^(n)', r'\underbrace(a+b)_(n)', r'\rect(E=mc^2)',
            'lim_(n→∞) a_n', 'sin x+cos y', 'α^2+β^2=γ^2', '"rate"="distance"/"time"',
            "x'+y''", '(_1^2)F_1^2', 'x_i^2', 'a_b_c+a^b^c',
            r'\bmatrix(a&b@c&d)', r'\Vmatrix(1&2@3&4)', '|x|+‖y‖',
            r'\left( \frac{a}{b} \right)', 'x²+H₂O', '(a+b)/(c+d)',
        ]
        for text in docs:
            with self.subTest(text=text):
                doc = U.from_unicodemath(text)
                self.assertEqual(U.to_unicodemath(U.from_unicodemath(U.to_unicodemath(doc))),
                                 U.to_unicodemath(doc))

    def test_lossy_forms_are_documented(self):
        # Fraction variants other than the bar fraction map to the closest
        # UnicodeMath operator; beveled and piece styles cannot be expressed.
        slash = M(C.frac([ch('a')], [ch('b')], variant='slash'))
        self.assertEqual(um(slash)[1], '⁄')
        parsed = U.from_unicodemath(um(slash))
        self.assertEqual(parsed['children'][0]['props'].get('variant'), 'slash')
        piece = M(C.frac([ch('1')], [ch('2')], variant='piece'))
        self.assertEqual(um(piece), '1/2')
        # Chemistry drawings become quoted literal text in a linear format.
        chem = M(C.template('chem-formula', [[C.text('H2O', 'chem')]], {'source': 'H2O'}))
        self.assertEqual(um(chem), '"H2O"')

    def test_property_corpus(self):
        rng = random.Random(20250101)
        base_chars = ['x', 'y', 'z', 'a', 'b', '2', '3', 'α', 'β', '∞']

        def seq(depth, max_len=3):
            return [atom(depth - rng.randrange(0, 2)) for _ in range(rng.randrange(1, max_len + 1))]

        def base_atom(depth):
            return rng.choice([ch(c) for c in base_chars])

        def atom(depth):
            if depth <= 0:
                return base_atom(depth)
            k = rng.randrange(7)
            if k == 0:
                return C.frac(seq(depth - 1), seq(depth - 1))
            if k == 1:
                return C.sqrt(seq(depth - 1))
            if k == 2:
                return C.sqrt(seq(depth - 1), seq(depth - 1)) if rng.random() < 0.4 else C.sqrt(seq(depth - 1))
            if k == 3:
                sub = seq(depth - 1) if rng.random() < 0.6 else []
                sup = seq(depth - 1) if rng.random() < 0.6 else []
                if not sub and not sup:
                    sup = [ch('2')]
                return C.scripts([atom(0)], sub, sup)
            if k == 4:
                op = rng.choice(['∑', '∏', '∫'])
                body = seq(depth - 1)
                sub = [base_atom(0)] if rng.random() < 0.5 else []
                sup = [base_atom(0)] if rng.random() < 0.5 else []
                return C.nary(op, body, sub, sup)
            if k == 5:
                left, right = rng.choice([('(', ')'), ('[', ']'), ('|', '|')])
                return C.fence(left, right, seq(depth - 1))
            return C.accent(rng.choice(['hat', 'bar', 'vec', 'tilde']), seq(depth - 1))

        for i in range(150):
            nodes = [atom(2) for _ in range(rng.randrange(1, 4))]
            ast = M(*nodes)
            with self.subTest(case=i):
                self.check_roundtrip(ast)

    def test_property_empty_and_whitespace_inputs(self):
        self.assertEqual(U.from_unicodemath('')['children'], [])
        self.assertEqual(U.from_unicodemath('   ')['children'], [])
        self.assertEqual(um(U.from_unicodemath(' a + b ')), 'a+b')


if __name__ == '__main__':
    unittest.main()
