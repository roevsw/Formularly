"""Tests for the LaTeX codec (latex_codec.py)."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import latex_codec as L  # noqa: E402
import linear_common as C  # noqa: E402

ch = C.char


def M(*nodes):
    return C.math(list(nodes))


def lx(doc):
    return L.to_latex(doc)


class LatexParseTests(unittest.TestCase):
    def test_fractions_roots_scripts(self):
        doc = L.from_latex(r'\frac{a}{b}')
        self.assertEqual(lx(doc), r'\frac{a}{b}')
        self.assertEqual(doc['children'][0]['template'], 'frac')
        self.assertEqual(lx(L.from_latex(r'\frac{a+b}{c-d}')), r'\frac{a+b}{c-d}')
        self.assertEqual(lx(L.from_latex(r'\tfrac{1}{2}')), r'\tfrac{1}{2}')
        self.assertEqual(lx(L.from_latex(r'\dfrac{a}{b}')), r'\frac{a}{b}')
        self.assertEqual(lx(L.from_latex(r'\sqrt{x+1}')), r'\sqrt{x+1}')
        self.assertEqual(lx(L.from_latex(r'\sqrt[3]{x}')), r'\sqrt[3]{x}')
        self.assertEqual(lx(L.from_latex(r'x_i^2')), r'x_{i}^{2}')
        self.assertEqual(lx(L.from_latex(r'x^2_i')), r'x_{i}^{2}')
        self.assertEqual(lx(L.from_latex(r'\binom{n}{k}')), r'\binom{n}{k}')

    def test_nary_and_limits(self):
        self.assertEqual(lx(L.from_latex(r'\sum_{k=1}^{n} k^2')), r'\sum_{k=1}^{n} k^{2}')
        self.assertEqual(lx(L.from_latex(r'\int_0^1 x \, dx')), r'\int_{0}^{1} x\,dx')
        self.assertEqual(lx(L.from_latex(r'\lim_{n \to \infty} a_n')), r'\lim\limits_{n\to \infty } a_{n}')
        doc = L.from_latex(r'\sum_{k=1}^{n} k')
        node = doc['children'][0]
        self.assertEqual(node['template'], 'nary')
        self.assertEqual(node['props']['op'], '∑')
        self.assertEqual(lx(L.from_latex(r'\operatorname{rank}(A)')), r'\operatorname{rank}(A)')

    def test_delimiters_and_environments(self):
        self.assertEqual(lx(L.from_latex(r'\left( \frac{a}{b} \right)')), r'\left( \frac{a}{b} \right)')
        self.assertEqual(lx(L.from_latex(r'\left[ x \right]')), r'\left[ x \right]')
        self.assertEqual(lx(L.from_latex(r'\left\{ a \middle| b \right\}')), r'\left\{ a \middle| b \right\}')
        self.assertEqual(lx(L.from_latex(r'\begin{pmatrix} a & b \\ c & d \end{pmatrix}')),
                         r'\begin{pmatrix} a & b \\ c & d \end{pmatrix}')
        self.assertEqual(lx(L.from_latex(r'\begin{bmatrix} 1 & 0 \\ 0 & 1 \end{bmatrix}')),
                         r'\begin{bmatrix} 1 & 0 \\ 0 & 1 \end{bmatrix}')
        self.assertEqual(lx(L.from_latex(r'\begin{cases} x & y \\ z & w \end{cases}')),
                         r'\begin{cases} x & y \\ z & w \end{cases}')
        self.assertEqual(lx(L.from_latex(r'\left\{ \begin{matrix} a \\ b \end{matrix} \right.')),
                         r'\left\{ \begin{matrix} a \\ b \end{matrix} \right.')
        out = L.from_latex(r'\begin{array}{c|c} 1 & 2 \\ 3 & 4 \end{array}')
        self.assertEqual(lx(out), r'\begin{array}{c|c} 1 & 2 \\ 3 & 4 \end{array}')
        self.assertEqual(out['children'][0]['props']['colLines'][0]['after'], 0)
        self.assertEqual(lx(L.from_latex(r'\begin{aligned} x &= 2 \\ y &= 3 \end{aligned}')),
                         r'\begin{aligned} x & =2 \\ y & =3 \end{aligned}')
        self.assertEqual(lx(L.from_latex(r'\begin{gathered} a \\ b \end{gathered}')),
                         r'\begin{gathered} a \\ b \end{gathered}')
        self.assertEqual(lx(L.from_latex(r'\begin{matrix} a & b \end{matrix}')),
                         r'\begin{matrix} a & b \end{matrix}')

    def test_accents_overunder_arrows_boxes(self):
        self.assertEqual(lx(L.from_latex(r'\hat{x} + \vec{v} + \bar{z}')), r'\hat{x}+\vec{v}+\bar{z}')
        self.assertEqual(lx(L.from_latex(r'\overline{AB}')), r'\overline{AB}')
        self.assertEqual(lx(L.from_latex(r'\underline{AB}')), r'\underline{AB}')
        self.assertEqual(lx(L.from_latex(r'\overbrace{a+b}^{n}')), r'\overbrace{a+b}^{n}')
        self.assertEqual(lx(L.from_latex(r'\underbrace{a+b}_{n}')), r'\underbrace{a+b}_{n}')
        self.assertEqual(lx(L.from_latex(r'\overrightarrow{AB}')), r'\overrightarrow{AB}')
        self.assertEqual(lx(L.from_latex(r'\overset{a}{b}')), r'\overset{a}{b}')
        self.assertEqual(lx(L.from_latex(r'\xrightarrow[g]{f}')), r'\xrightarrow[g]{f}')
        self.assertEqual(lx(L.from_latex(r'\boxed{E = mc^2}')), r'\boxed{E=mc^{2}}')
        self.assertEqual(lx(L.from_latex(r'\cancel{x} + \bcancel{y} + \xcancel{z}')),
                         r'\cancel{x}+\bcancel{y}+\xcancel{z}')
        self.assertEqual(lx(L.from_latex(r'\phantom{x} + y')), r'\phantom{x}+y')
        self.assertEqual(lx(L.from_latex(r'\prescript{2}{1}{F}')), r'\prescript{2}{1}{F}')
        self.assertEqual(lx(L.from_latex(r'\tensor{F}{a}{b}{c}{d}')), r'\tensor{F}{a}{b}{c}{d}')
        self.assertEqual(lx(L.from_latex(r'\substack{a \\ b}')), r'\substack{a \\ b}')

    def test_text_styles_colors_unicode(self):
        self.assertEqual(lx(L.from_latex(r'\text{rate} = \frac{\text{distance}}{\text{time}}')),
                         r'\text{rate}=\frac{\text{distance}}{\text{time}}')
        self.assertEqual(lx(L.from_latex(r'\sin x + \cos y')), r'\operatorname{sin}x+\operatorname{cos}y')
        self.assertEqual(lx(L.from_latex(r'\alpha + \beta = \gamma')), r'\alpha +\beta =\gamma')
        self.assertEqual(lx(L.from_latex(r'\mathbf{v} = \mathbb{R}^n')), r'\mathbf{v}=\mathbb{R}^{n}')
        self.assertEqual(lx(L.from_latex(r'\textcolor{red}{x+1}')),
                         r'\textcolor{red}{x}\textcolor{red}{+}\textcolor{red}{1}')
        self.assertEqual(lx(L.from_latex('x² + H₂O')), r'x^{2}+H_{2}O')
        self.assertEqual(lx(L.from_latex(r'$$a+b$$')), r'a+b')
        self.assertEqual(lx(L.from_latex(r'\(a+b\)')), r'a+b')
        self.assertEqual(lx(L.from_latex(r'\[a+b\]')), r'a+b')
        self.assertEqual(lx(L.from_latex('a % comment\n+b')), 'a+b')

    def test_chemistry_and_unknowns(self):
        ce = L.from_latex(r'\ce{H2O}')
        self.assertEqual(ce['children'][0]['template'], 'chem-formula')
        self.assertEqual(lx(ce), r'\ce{H2O}')
        eq = L.from_latex(r'\ce{A -> B}')
        self.assertEqual(eq['children'][0]['template'], 'chem-equation')
        self.assertEqual(lx(eq), r'\ce{A -> B}')
        self.assertEqual(lx(L.from_latex(r'\chemfig{CC(=O)O}')), r'\chemfig{CC(=O)O}')
        self.assertEqual(lx(L.from_latex(r'\orbital{1s2 2s2}')), r'\orbital{1s2 2s2}')
        doc = L.from_latex(r'\unknowncmd{x}')
        self.assertEqual(lx(doc), r'\unknowncmdx')
        self.assertEqual(doc['children'][0]['props']['unknownLatex'], r'\unknowncmd')

    def test_warnings_and_tolerance(self):
        details = L.parse_latex_details(r'\frac{a}{b')
        self.assertTrue(details['warnings'])
        self.assertEqual(details['doc']['type'], 'math')
        details2 = L.parse_latex_details(r'\left( x')
        self.assertTrue(any('right' in w for w in details2['warnings']))
        details3 = L.parse_latex_details(r'\begin{weird} a \\ b \end{weird}')
        self.assertTrue(any('weird' in w for w in details3['warnings']))

    def test_direct_helpers(self):
        tokens = L.tokenize(r'a+\frac{1}{2}')
        self.assertEqual([t['type'] for t in tokens][:3], ['char', 'char', 'command'])
        self.assertEqual(L.normalize_unicode_scripts('x²'), 'x^{2}')
        self.assertEqual(L.to_latex(ch('x')), 'x')
        self.assertEqual(L.to_latex([ch('a'), ch('+'), ch('b')]), 'a+b')
        self.assertEqual(L.to_latex(C.math([ch('x')]), display=True), '$$x$$')
        self.assertEqual(L.to_latex(C.math([ch('x')]), display=True, no_delimiters=True), 'x')


class LatexRoundTripTests(unittest.TestCase):
    def test_roundtrip_corpus(self):
        corpus = [
            r'\frac{a}{b}', r'\frac{a+b}{c-d}', r'\sqrt{x+1}', r'\sqrt[3]{x}',
            r'x_i^2 + y^2_i', r'\sum_{k=1}^{n} k^2', r'\int_0^1 x \, dx',
            r'\left( \frac{a}{b} \right)', r'\left[ x \right]',
            r'\hat{x} + \vec{v} + \bar{z}', r'\overline{AB}', r'\overbrace{a+b}^{n}',
            r'\underbrace{a+b}_{n}', r'\begin{pmatrix} a & b \\ c & d \end{pmatrix}',
            r'\begin{bmatrix} 1 & 0 \\ 0 & 1 \end{bmatrix}',
            r'\begin{cases} x & y \\ z & w \end{cases}', r'\binom{n}{k}',
            r'\text{rate} = \frac{\text{distance}}{\text{time}}', r'\sin x + \cos y',
            r'\alpha + \beta = \gamma', r'\lim_{n \to \infty} a_n',
            r'\mathbf{v} + \mathbb{R}^n', r'\boxed{E = mc^2}', r'\cancel{x}',
            r'\xrightarrow[g]{f}', r'\left\{ a \middle| b \right\}',
            r'\begin{aligned} x &= 2 \\ y &= 3 \end{aligned}',
            r'\begin{gathered} a \\ b \end{gathered}',
            r'\begin{array}{c|c} 1 & 2 \\ 3 & 4 \end{array}',
            r'\operatorname{rank}(A)', r'\frac{1}{2} + \frac{1}{3}',
            r'\sqrt{\frac{a}{b}}', r'a^{b^{c}}', r'a_{b_{c}}', r'\tfrac{1}{2}',
            r'\prescript{2}{1}{F}', r'\tensor{F}{a}{b}{c}{d}', r'\phantom{x} + y',
            r'\not=', r'\ce{H2O}', r'\ce{A -> B}', r'\textcolor{blue}{x}',
            r'x^{\prime}', r'\left. x \right|', r'\int\limits_0^1 x\,dx',
        ]
        for src in corpus:
            with self.subTest(src=src):
                doc = L.from_latex(src)
                text = L.to_latex(doc)
                doc2 = L.from_latex(text)
                self.assertTrue(C.ast_equal(doc, doc2, keep_layout=True),
                                msg='%s -> %s\n%s\n%s' % (
                                    src, text,
                                    json.dumps(C.canonical_ast(doc, keep_layout=True), ensure_ascii=False),
                                    json.dumps(C.canonical_ast(doc2, keep_layout=True), ensure_ascii=False)))

    def test_direct_node_serialization(self):
        ast = M(C.frac([ch('a'), ch('+'), ch('b')], [ch('c')]))
        self.assertEqual(L.to_latex(ast), r'\frac{a+b}{c}')
        node = C.accent('hat', [ch('x')])
        self.assertEqual(L.to_latex(node), r'\hat{x}')
        self.assertEqual(L.to_latex(C.matrix([[[ch('a')], [ch('b')]]], fence='paren')),
                         r'\begin{pmatrix} a & b \end{pmatrix}')


if __name__ == '__main__':
    unittest.main()
