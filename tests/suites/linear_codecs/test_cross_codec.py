"""Cross-checks between the LaTeX and UnicodeMath codecs."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import latex_codec as L  # noqa: E402
import linear_common as C  # noqa: E402
import unicodemath as U  # noqa: E402


class CrossCodecTests(unittest.TestCase):
    def test_latex_to_unicodemath_equivalence(self):
        corpus = [
            r'\frac{a}{b}', r'\frac{a+b}{c-d}', r'\sqrt{x+1}', r'\sqrt[3]{x}',
            r'x_i^2 + y^2_i', r'\sum_{k=1}^{n} k^2', r'\int_0^1 x \, dx',
            r'\left( \frac{a}{b} \right)', r'\left[ x \right]',
            r'\hat{x} + \vec{v} + \bar{z}', r'\overline{AB}',
            r'\overbrace{a+b}^{n}', r'\underbrace{a+b}_{n}',
            r'\begin{pmatrix} a & b \\ c & d \end{pmatrix}',
            r'\begin{bmatrix} 1 & 0 \\ 0 & 1 \end{bmatrix}',
            r'\begin{cases} x & y \\ z & w \end{cases}', r'\binom{n}{k}',
            r'\text{rate} = \frac{\text{distance}}{\text{time}}',
            r'\sin x + \cos y', r'\alpha + \beta = \gamma',
            r'\lim_{n \to \infty} a_n', r'\mathbf{v} = \mathbb{R}^n',
            r'\boxed{E = mc^2}', r'\cancel{x}', r'\xrightarrow[g]{f}',
            r'\left\{ a \middle| b \right\}',
            r'\begin{aligned} x &= 2 \\ y &= 3 \end{aligned}',
            r'\begin{gathered} a \\ b \end{gathered}',
            r'\begin{array}{c|c} 1 & 2 \\ 3 & 4 \end{array}',
            r'\operatorname{rank}(A)', r'\sqrt{\frac{a}{b}}',
            r'a^{b^{c}}', r'a_{b_{c}}', r'\prescript{2}{1}{F}',
            r'\tensor{F}{a}{b}{c}{d}', r'\phantom{x} + y', r'\not=',
        ]
        for src in corpus:
            with self.subTest(src=src):
                latex_doc = L.from_latex(src)
                um = U.to_unicodemath(latex_doc)
                um_doc = U.from_unicodemath(um)
                self.assertTrue(C.ast_equal(latex_doc, um_doc, keep_layout=False),
                                msg='%s -> %s\n%s\n%s' % (
                                    src, um,
                                    json.dumps(C.canonical_ast(latex_doc, keep_layout=False), ensure_ascii=False),
                                    json.dumps(C.canonical_ast(um_doc, keep_layout=False), ensure_ascii=False)))
                # and the round trip back through LaTeX
                latex2 = L.from_latex(L.to_latex(um_doc))
                self.assertTrue(C.ast_equal(um_doc, latex2, keep_layout=False))

    def test_unicodemath_to_latex_equivalence(self):
        corpus = [
            'a/(b+c)', 'x_1^2+y_i', '√(x+1)+√(3&x)', '∑_(k=1)^n k^2',
            '∫_0^1 x dx', '|x|+[y]', '{a│b}', r'\pmatrix(a&b@c&d)',
            r'\bmatrix(1&0@0&1)', r'\cases(x&y@z&w)', r'\eqarray(x&=2@y&=3)',
            r'\hat(x)+\vec(v)', r'\overbar(AB)+\underbar(CD)',
            r'\overbrace(a+b)^(n)', r'\underbrace(a+b)_(n)', '(n¦k)',
            r'\rect(E=mc^2)', r'\rect(16&x)', '"rate"="distance"/"time"',
            'sin x+cos y', 'α+β=γ', 'lim_(n→∞) a_n', "x'+y''",
            '(_1^2)F_1^2', 'x²+H₂O', r'\left( x \right)',
            r'\mathbf(v)+\mathbb(R)', r'\bar(x)+x\u0302',
        ]
        for src in corpus:
            with self.subTest(src=src):
                doc = U.from_unicodemath(src)
                latex = L.to_latex(doc)
                doc2 = L.from_latex(latex)
                self.assertTrue(C.ast_equal(doc, doc2, keep_layout=False),
                                msg='%s -> %s\n%s\n%s' % (
                                    src, latex,
                                    json.dumps(C.canonical_ast(doc, keep_layout=False), ensure_ascii=False),
                                    json.dumps(C.canonical_ast(doc2, keep_layout=False), ensure_ascii=False)))

    def test_documented_differences_are_lossy_not_broken(self):
        # Fraction variants beyond bar/slash degrade to a plain fraction.
        doc = U.from_unicodemath('1/2')
        self.assertEqual(U.to_unicodemath(doc), '1/2')
        # Chemistry drawings cannot be represented in either linear syntax.
        chem = L.from_latex(r'\ce{H2O}')
        self.assertEqual(U.to_unicodemath(chem), '"H2O"')


if __name__ == '__main__':
    unittest.main()
