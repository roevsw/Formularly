from __future__ import annotations

import json
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

from equation_editor.eqguard.canonical import canonical_json, classify_bytes, seal_payload
from equation_editor.eqguard.errors import ImageError, PayloadError, XMLSecurityError
from equation_editor.eqguard.pngsafe import inspect_png
from equation_editor.eqguard.scan import scan_package
from equation_editor.eqguard.xmlsafe import parse_xml


def mutate(blob: bytes, rng: random.Random, count: int = 4) -> bytes:
    data = bytearray(blob)
    if not data:
        return bytes(data)
    for _ in range(count):
        index = rng.randrange(len(data))
        data[index] ^= 1 << rng.randrange(8)
    return bytes(data)


class FuzzTests(unittest.TestCase):
    def test_scanner_never_raises_on_mutated_packages(self):
        record = helpers.sample_record()
        sealed = canonical_json(seal_payload(record))
        clean = helpers.make_docx(
            body='<w:p><w:tag w:val="eqe:v1:eq_0123456789AB"/><m:oMath/></w:p>',
            extra_parts={
                "customXml/item1.xml": helpers.customxml_equations_xml([record]),
                "word/media/image1.png": helpers.build_png(text_chunks=[
                    ("Formularly", sealed.decode("utf-8"), "iTXt")]),
                "word/media/eq.svg": "<svg xmlns='http://www.w3.org/2000/svg'><path d='M0 0'/></svg>",
            },
        )
        rng = random.Random(20260101)
        for _ in range(60):
            blob = mutate(clean, rng, count=rng.choice([1, 2, 8]))
            report = scan_package(blob, name="fuzz.docx")
            data = json.loads(report.to_json())
            self.assertIn("ok", data)
            self.assertEqual(data["name"], "fuzz.docx")

    def test_scanner_never_raises_on_random_bytes(self):
        rng = random.Random(7)
        for size in (0, 1, 4, 16, 64, 256):
            for _ in range(5):
                blob = bytes(rng.randrange(256) for _ in range(size))
                report = scan_package(blob)
                self.assertFalse(report.ok)
                json.loads(report.to_json())

    def test_xml_parser_only_raises_security_error(self):
        rng = random.Random(11)
        seeds = [
            b"<w:document xmlns:w='urn:w'><w:body><w:p><w:r><w:t>x</w:t></w:r></w:p></w:body></w:document>",
            b"<a x='1'>&amp;<b/><![CDATA[c]]><!--k--></a>",
            b"<?xml version='1.0' encoding='UTF-8'?><root/>",
        ]
        for _ in range(150):
            base = rng.choice(seeds)
            data = mutate(base, rng, count=rng.choice([1, 3]))
            try:
                parse_xml(data)
            except XMLSecurityError:
                pass

    def test_json_classifier_only_returns_verdicts(self):
        rng = random.Random(13)
        seeds = [
            canonical_json(seal_payload(helpers.sample_record())),
            b'{"ast": {"type": "math", "children": []}, "id": "eq_1", "rev": 1, "kind": "inline"}',
            b'{"format": "formularly-equation", "version": 1, "payload": {"ast": {}}}',
            b"[" * 200 + b"]" * 200,
            b'{"a": NaN, "b": 1e999}',
        ]
        for _ in range(200):
            data = mutate(rng.choice(seeds), rng, count=rng.choice([1, 2, 5]))
            verdict = classify_bytes(data)
            self.assertIn(verdict.status, ("own", "tampered", "damaged", "foreign", "unknown"))
            json.dumps(verdict.to_dict())

    def test_png_reader_only_raises_image_error(self):
        rng = random.Random(17)
        seeds = [
            helpers.build_png(text_chunks=[("Formularly", "{}", "iTXt")]),
            helpers.build_png(text_chunks=[("Formularly", "{}", "zTXt")]),
            helpers.build_png(width=3, height=2),
        ]
        for _ in range(150):
            data = mutate(rng.choice(seeds), rng, count=rng.choice([1, 4]))
            try:
                inspect_png(data)
            except ImageError:
                pass

    def test_canonical_json_rejects_bad_values_with_payload_error(self):
        bad_values = [
            {"x": float("nan")}, {"x": float("inf")}, {"x": object()},
            {"x": b"bytes"}, {1: "non-string key"},
        ]
        for value in bad_values:
            with self.assertRaises(PayloadError):
                canonical_json(value)


if __name__ == "__main__":
    unittest.main()
