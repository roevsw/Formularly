from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401

from equation_editor.eqguard.errors import XMLSecurityError
from equation_editor.eqguard.limits import XMLLimits
from equation_editor.eqguard.xmlsafe import check_xml, local_name, namespace_of, parse_xml, walk_xml

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


class XmlParseTests(unittest.TestCase):
    def test_parse_namespaces_attributes_text_tail(self):
        data = (f'<w:document xmlns:w="{W}" w:rsid="1" xml:space="preserve">'
                '<w:body><w:p><w:r><w:t>one</w:t></w:r><w:r><w:t>two</w:t></w:r></w:p>'
                '<w:p/></w:body></w:document>').encode("utf-8")
        root = parse_xml(data)
        self.assertEqual(root.tag, f"{{{W}}}document")
        self.assertEqual(local_name(root.tag), "document")
        self.assertEqual(namespace_of(root.tag), W)
        self.assertEqual(root.attrib[f"{{{W}}}rsid"], "1")
        body = root[0]
        self.assertEqual(len(body), 2)
        texts = [el.text for el in root.iter() if local_name(el.tag) == "t"]
        self.assertEqual(texts, ["one", "two"])

    def test_cdata_and_comments_and_entities(self):
        data = b'<a><!-- note --><b><![CDATA[<x> & y]]></b><c>a &amp; b &#65;</c></a>'
        root = parse_xml(data)
        self.assertEqual(root[0].text, "<x> & y")
        self.assertEqual(root[1].text, "a & b A")
        stats = check_xml(data)
        self.assertEqual(stats.elements, 3)
        self.assertEqual(stats.comments, 1)

    def test_text_input_is_accepted(self):
        root = parse_xml("<a>hé</a>")
        self.assertEqual(root.text, "hé")

    def test_malformed_documents(self):
        for data in (b"<a><b></a>", b"not xml", b"<a", b"<a>&unknown;</a>",
                     b'<p:a xmlns:p="urn:x"><q:b/></p:a>'):
            with self.assertRaises(XMLSecurityError) as ctx:
                parse_xml(data)
            self.assertEqual(ctx.exception.code, "xml.malformed", data)


class XmlSecurityTests(unittest.TestCase):
    def test_doctype_is_refused(self):
        docs = [
            b'<!DOCTYPE x><x/>',
            b'<!DOCTYPE x [<!ENTITY a "boom">]><x>&a;</x>',
            b'<!DOCTYPE x SYSTEM "http://example.invalid/x.dtd"><x/>',
            b'<!DOCTYPE x [<!ENTITY % p SYSTEM "file:///etc/passwd"> %p;]><x/>',
            b'<!DOCTYPE x [<!ELEMENT x ANY>]><x/>',
            b'<!DOCTYPE x [<!ATTLIST x a CDATA #IMPLIED>]><x/>',
        ]
        for data in docs:
            with self.assertRaises(XMLSecurityError) as ctx:
                parse_xml(data)
            self.assertEqual(ctx.exception.code, "xml.doctype", data[:40])

    def test_billion_laughs_is_refused_immediately(self):
        entities = "".join(
            f'<!ENTITY e{i} "{"&e%d;" % (i - 1) * 10 if i else "lol"}">' for i in range(1, 10)
        )
        data = f'<!DOCTYPE x [{entities}]><x>&e9;</x>'.encode("utf-8")
        with self.assertRaises(XMLSecurityError) as ctx:
            parse_xml(data)
        self.assertEqual(ctx.exception.code, "xml.doctype")

    def test_processing_instructions_are_refused(self):
        for data in (b'<?xml-stylesheet href="http://x/y.css"?><a/>', b'<a><?pi data?></a>'):
            with self.assertRaises(XMLSecurityError) as ctx:
                parse_xml(data)
            self.assertEqual(ctx.exception.code, "xml.processing_instruction")

    def test_bad_version_or_encoding_declaration(self):
        with self.assertRaises(XMLSecurityError) as ctx:
            parse_xml(b'<?xml version="1.1"?><a/>')
        self.assertEqual(ctx.exception.code, "xml.version")
        with self.assertRaises(XMLSecurityError) as ctx:
            parse_xml(b'<?xml version="1.0" encoding="windows-1252"?><a/>')
        self.assertEqual(ctx.exception.code, "xml.encoding")

    def test_size_depth_element_attribute_limits(self):
        with self.assertRaises(XMLSecurityError) as ctx:
            parse_xml(b"<a>" + b"x" * 100 + b"</a>", XMLLimits(max_bytes=50))
        self.assertEqual(ctx.exception.code, "xml.too_large")
        with self.assertRaises(XMLSecurityError) as ctx:
            parse_xml(b"<a><b><c/></b></a>", XMLLimits(max_depth=2))
        self.assertEqual(ctx.exception.code, "xml.too_deep")
        with self.assertRaises(XMLSecurityError) as ctx:
            parse_xml(b"<a><b/><c/></a>", XMLLimits(max_elements=2))
        self.assertEqual(ctx.exception.code, "xml.too_many_elements")
        with self.assertRaises(XMLSecurityError) as ctx:
            parse_xml(b'<a x="1" y="2" z="3"/>', XMLLimits(max_attributes_per_element=2))
        self.assertEqual(ctx.exception.code, "xml.too_many_attributes")
        with self.assertRaises(XMLSecurityError) as ctx:
            parse_xml(b'<a x="' + b"v" * 100 + b'"/>', XMLLimits(max_attribute_length=20))
        self.assertEqual(ctx.exception.code, "xml.attribute_too_long")

    def test_text_and_comment_limits(self):
        with self.assertRaises(XMLSecurityError) as ctx:
            parse_xml(b"<a>" + b"x" * 100 + b"</a>", XMLLimits(max_text_chunk=20))
        self.assertEqual(ctx.exception.code, "xml.text_too_large")
        with self.assertRaises(XMLSecurityError) as ctx:
            parse_xml(b"<a>" + b"x" * 30 + b"<b>" + b"y" * 30 + b"</b></a>",
                      XMLLimits(max_text_chunk=64, max_total_text=40))
        self.assertEqual(ctx.exception.code, "xml.text_too_large")
        with self.assertRaises(XMLSecurityError) as ctx:
            parse_xml(b"<!--" + b"c" * 100 + b"--><a/>", XMLLimits(max_comment_bytes=20))
        self.assertEqual(ctx.exception.code, "xml.comment_too_large")
        with self.assertRaises(XMLSecurityError) as ctx:
            parse_xml(b"<!--a--><!--b--><a/>", XMLLimits(max_comments=1))
        self.assertEqual(ctx.exception.code, "xml.too_many_comments")


class WalkTests(unittest.TestCase):
    def test_walk_events_and_stats(self):
        events = []
        data = b'<a x="1"><b>t</b><b>u</b></a>'
        stats = walk_xml(data, start=lambda tag, attrs: events.append(("s", tag, dict(attrs))),
                         end=lambda tag: events.append(("e", tag)),
                         text=lambda text: events.append(("t", text)))
        self.assertEqual(stats.elements, 3)
        self.assertEqual(stats.max_depth, 2)
        self.assertEqual(stats.attributes, 1)
        self.assertEqual(stats.text_bytes, 2)
        self.assertEqual(events[0], ("s", "a", {"x": "1"}))
        self.assertEqual(events[-1], ("e", "a"))

    def test_walk_enforces_limits(self):
        with self.assertRaises(XMLSecurityError) as ctx:
            walk_xml(b"<a>" * 10 + b"</a>" * 10, XMLLimits(max_depth=4))
        self.assertEqual(ctx.exception.code, "xml.too_deep")


if __name__ == "__main__":
    unittest.main()
