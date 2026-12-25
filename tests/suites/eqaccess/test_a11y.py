import unittest

from equation_editor.eqaccess import a11y, ast as A, speech as S

ch, tx = A.char, A.text


def sample():
    return A.create_math([ch("x"), ch("="), A.frac([ch("1")], [ch("2")])])


class OoxmlAttrsTests(unittest.TestCase):
    def test_picture_attributes(self):
        attrs = a11y.ooxml_picture_attrs(sample(), index=3)
        self.assertEqual(attrs["name"], "Formularly Equation 3")
        self.assertEqual(attrs["descr"], "x equals 1 over 2.")
        self.assertEqual(attrs["title"], "x = 1/2")
        self.assertEqual(attrs, a11y.ooxml_picture_attrs(sample(), index=3))

    def test_equation_id_name(self):
        attrs = a11y.ooxml_picture_attrs(sample(), equation_id="eq_ABC123")
        self.assertEqual(attrs["name"], "Formularly Equation eq_ABC123")
        self.assertEqual(a11y.ooxml_name(sample(), equation_id="eq_X"), "Formularly Equation eq_X")
        self.assertEqual(a11y.ooxml_name(sample()), "Formularly Equation")

    def test_empty_equation_has_non_empty_fallback(self):
        empty = A.create_math([])
        attrs = a11y.ooxml_picture_attrs(empty)
        self.assertTrue(attrs["descr"])
        self.assertTrue(attrs["title"])
        self.assertTrue(attrs["name"])
        self.assertNotEqual(a11y.accessible_name(empty), "")

    def test_long_description_is_capped(self):
        long_text = "x" * 400
        doc = A.create_math([tx(long_text, "text")])
        attrs = a11y.ooxml_picture_attrs(doc)
        self.assertLessEqual(len(attrs["descr"]), a11y.OOXML_ALT_TEXT_LIMIT)
        self.assertTrue(attrs["descr"].endswith("…"))
        self.assertLessEqual(len(attrs["title"]), a11y.OOXML_ALT_TEXT_LIMIT)

    def test_lang_is_not_written_as_an_ooxml_attribute(self):
        attrs = a11y.ooxml_picture_attrs(sample(), lang="en-GB")
        self.assertEqual(set(attrs), {"name", "descr", "title"})
        self.assertEqual(a11y.picture_metadata(sample(), lang="en-GB")["lang"], "en-GB")

    def test_picture_metadata_matches_office_fields(self):
        attrs = a11y.ooxml_picture_attrs(sample(), index=1)
        meta = a11y.picture_metadata(sample())
        self.assertEqual(meta["alt"], attrs["descr"])
        self.assertEqual(meta["title"], attrs["title"])
        self.assertEqual(meta["lang"], "en")
        self.assertEqual(a11y.picture_metadata(sample(), lang="de")["lang"], "de")


class SvgTests(unittest.TestCase):
    def test_svg_attributes_and_markup(self):
        attrs = a11y.svg_a11y_attrs(sample(), lang="en")
        self.assertEqual(attrs["role"], "img")
        self.assertEqual(attrs["aria-labelledby"], "eq-title eq-desc")
        self.assertEqual(attrs["focusable"], "false")
        self.assertEqual(attrs["lang"], "en")
        markup = a11y.svg_a11y_markup(sample())
        self.assertIn('<title id="eq-title">x = 1/2</title>', markup)
        self.assertIn('<desc id="eq-desc">x equals 1 over 2.</desc>', markup)

    def test_svg_escapes_markup_characters(self):
        doc = A.create_math([tx("a < b & c > d", "text")])
        markup = a11y.svg_a11y_markup(doc)
        self.assertIn("&lt;", markup)
        self.assertIn("&amp;", markup)
        self.assertNotIn("a < b", markup)

    def test_interactive_svg_exposes_focus(self):
        attrs = a11y.svg_a11y_attrs(sample(), interactive=True)
        self.assertEqual(attrs["tabindex"], "0")
        self.assertEqual(attrs["role"], "img")

    def test_custom_ids(self):
        attrs = a11y.svg_a11y_attrs(sample(), title_id="t1", desc_id="d1")
        self.assertEqual(attrs["aria-labelledby"], "t1 d1")
        markup = a11y.svg_a11y_markup(sample(), title_id="t1", desc_id="d1")
        self.assertIn('id="t1"', markup)
        self.assertIn('id="d1"', markup)

    def test_svg_without_ids_falls_back_to_aria_label(self):
        attrs = a11y.svg_a11y_attrs(sample(), title_id="", desc_id="")
        self.assertEqual(attrs["aria-label"], "x equals 1 over 2.")
        self.assertNotIn("aria-labelledby", attrs)


class HtmlTests(unittest.TestCase):
    def test_html_equation_display_and_inline(self):
        display = a11y.html_equation(sample())
        self.assertTrue(display.startswith('<div role="math" aria-label="x equals 1 over 2."'))
        self.assertIn('data-equation-style="display"', display)
        self.assertIn('<math xmlns="http://www.w3.org/1998/Math/MathML" display="block"', display)
        inline_doc = A.create_math([ch("x")], style="inline")
        inline = a11y.html_equation(inline_doc)
        self.assertTrue(inline.startswith('<span role="math"'))
        self.assertIn('display="inline"', inline)
        self.assertIn("</span>", inline)

    def test_block_override_and_lang(self):
        inline_doc = A.create_math([ch("x")], style="inline")
        html = a11y.html_equation(inline_doc, block=True, lang="fr", interactive=True)
        self.assertTrue(html.startswith("<div "))
        self.assertIn('lang="fr"', html)
        self.assertIn('tabindex="0"', html)

    def test_html_img_attributes(self):
        attrs = a11y.html_img_attrs(sample(), src="data:image/png;base64,AAA")
        self.assertEqual(attrs["alt"], "x equals 1 over 2.")
        self.assertEqual(attrs["title"], "x = 1/2")
        self.assertEqual(attrs["src"], "data:image/png;base64,AAA")

    def test_accessibility_attributes_escape_quotes(self):
        doc = A.create_math([tx('say "hi"', "text")])
        html = a11y.html_equation(doc)
        self.assertIn("&quot;", html)
        self.assertNotIn('aria-label="say "hi""', html)


if __name__ == "__main__":
    unittest.main()
