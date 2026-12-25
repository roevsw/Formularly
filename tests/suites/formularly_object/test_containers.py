"""PNG, SVG, customXml and blob carriers of the payload."""
from __future__ import annotations

import json
import struct
import unittest
import zlib

import _support as S

from equation_editor.formularly_object import (PayloadError, build_item_props_xml,
                               build_store_xml, canonical_json,
                               embed_png_payload, embed_svg_payload,
                               extract_png_payload, extract_svg_payload,
                               find_payload_blobs, inspect_png, inspect_svg,
                               iter_png_chunks, parse_item_props_xml,
                               parse_payload_bytes, parse_store_xml,
                               payload_hash, png_size, png_text_chunks,
                               sha256_hex, svg_size_pt, validate_payload)
from equation_editor.formularly_object import constants as C
from equation_editor.formularly_object.containers import _encode_itxt, _png_chunk


class PngCarrierTests(unittest.TestCase):
    def setUp(self):
        self.payload = S.make_object().to_payload()
        self.png = S.make_png(4, 3)

    def test_plain_png_has_no_payload(self):
        info = inspect_png(self.png)
        self.assertIsNone(info["payload"])
        self.assertEqual((info["width_px"], info["height_px"]), (4, 3))
        self.assertEqual(info["bad_crc"], [])
        self.assertIsNone(extract_png_payload(self.png))

    def test_embed_and_extract_round_trip(self):
        wrapped = embed_png_payload(self.png, self.payload)
        self.assertNotEqual(wrapped, self.png)
        self.assertEqual(extract_png_payload(wrapped), self.payload)
        info = inspect_png(wrapped)
        self.assertEqual(info["source_chunk"], "iTXt")
        self.assertEqual((info["width_px"], info["height_px"]), (4, 3))
        self.assertEqual(info["bad_crc"], [])
        self.assertEqual(info["id_mirror"], self.payload["id"])
        self.assertEqual(info["rev_mirror"], str(self.payload["rev"]))
        self.assertEqual(info["baseline_mirror"], str(self.payload["render"]["baseline_half_points"]))
        self.assertEqual(info["hash_mirror"], self.payload["hashes"]["payload"])
        self.assertEqual(info["software"], C.GENERATOR)

    def test_itxt_chunk_layout(self):
        wrapped = embed_png_payload(self.png, self.payload)
        chunks = [c for c in iter_png_chunks(wrapped) if c.type == b"iTXt"]
        self.assertEqual(len(chunks), 1)
        data = chunks[0].data
        self.assertTrue(data.startswith(b"formularly.equation\x00"))
        rest = data[len(b"formularly.equation\x00"):]
        self.assertEqual(rest[0], 0)  # uncompressed
        self.assertEqual(rest[1], 0)  # compression method
        self.assertEqual(rest[2:4], b"\x00\x00")  # empty language and translated keyword
        self.assertEqual(rest[4:].decode("utf-8"), canonical_json(self.payload))

    def test_embedding_is_idempotent_and_replaces_mirrors(self):
        first = embed_png_payload(self.png, self.payload)
        second = embed_png_payload(first, self.payload)
        self.assertEqual(first, second)
        texts = [c for c in iter_png_chunks(second) if c.type in (b"tEXt", b"iTXt")]
        keywords = [c.keyword for c in texts]
        self.assertEqual(keywords.count(C.PNG_TEXT_KEYWORD), 1)
        self.assertEqual(keywords.count(C.PNG_ID_KEYWORD), 1)

    def test_compressed_itxt_is_accepted(self):
        text = canonical_json(self.payload)
        extra = _png_chunk(b"iTXt", _encode_itxt(C.PNG_TEXT_KEYWORD, text, compressed=True))
        # insert before IEND
        idx = self.png.rfind(b"\x00\x00\x00\x00IEND")
        wrapped = self.png[:idx] + extra + self.png[idx:]
        self.assertEqual(extract_png_payload(wrapped), self.payload)

    def test_bad_crc_is_flagged(self):
        wrapped = bytearray(embed_png_payload(self.png, self.payload))
        pos = wrapped.find(b"IHDR")
        wrapped[pos + 4] ^= 0xFF
        info = inspect_png(bytes(wrapped))
        self.assertIn("IHDR", info["bad_crc"])

    def test_malformed_carriers_raise(self):
        with self.assertRaises(PayloadError):
            inspect_png(b"not a png")
        with self.assertRaises(PayloadError):
            embed_png_payload(b"not a png", self.payload)
        with self.assertRaises(PayloadError):
            embed_png_payload(self.png, {"format": "something-else"})
        bad_json = self.png[:self.png.rfind(b"\x00\x00\x00\x00IEND")] + _png_chunk(
            b"iTXt", _encode_itxt(C.PNG_TEXT_KEYWORD, "{not json")) + self.png[self.png.rfind(b"\x00\x00\x00\x00IEND"):]
        with self.assertRaises(PayloadError):
            inspect_png(bad_json)

    def test_png_size(self):
        self.assertEqual(png_size(self.png), (4, 3))
        self.assertEqual(png_size(embed_png_payload(self.png, self.payload)), (4, 3))


class SvgCarrierTests(unittest.TestCase):
    def setUp(self):
        self.payload = S.make_object().to_payload()
        self.svg = S.make_svg()

    def test_embed_extract_round_trip(self):
        wrapped = embed_svg_payload(self.svg, self.payload)
        self.assertEqual(extract_svg_payload(wrapped), self.payload)
        self.assertIn(b'<path d="M 0 0 L 10 10"/>', wrapped)
        self.assertTrue(wrapped.startswith(b'<?xml version="1.0" encoding="UTF-8"?>'))
        info = inspect_svg(wrapped)
        self.assertTrue(info["metadata_found"])
        self.assertEqual(info["width"], "48pt")
        self.assertEqual(info["height"], "18pt")

    def test_metadata_element_shape(self):
        wrapped = embed_svg_payload(self.svg, self.payload).decode("utf-8")
        self.assertIn(f'id="{C.SVG_METADATA_ID}"', wrapped)
        self.assertEqual(wrapped.count("<metadata"), 1)
        # the metadata text is escaped XML, not raw tags
        self.assertNotIn("</metadata><", wrapped)

    def test_reembedding_replaces_existing_metadata(self):
        once = embed_svg_payload(self.svg, self.payload)
        other = S.make_object(eq_id="eq_0123456789AB").to_payload()
        twice = embed_svg_payload(once, other)
        self.assertEqual(extract_svg_payload(twice), other)
        self.assertEqual(twice.decode("utf-8").count("<metadata"), 1)
        self.assertEqual(extract_svg_payload(embed_svg_payload(twice, self.payload)), self.payload)

    def test_xml_special_characters_round_trip(self):
        payload = S.make_object().to_payload()
        payload["latex"] = "a < b & c > d ]]> e"
        obj_payload = json.loads(json.dumps(payload))
        from equation_editor.formularly_object import EquationObject
        rebuilt = EquationObject.from_payload(obj_payload)
        rebuilt.stamp()
        wrapped = embed_svg_payload(self.svg, rebuilt.to_payload())
        self.assertEqual(extract_svg_payload(wrapped), rebuilt.to_payload())

    def test_foreign_metadata_is_not_mistaken_for_a_payload(self):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="10pt" height="5pt">'
            '<metadata>{"generator":"eqrender","width_pt":10}</metadata>'
            '<rect width="10" height="5"/></svg>'
        ).encode("utf-8")
        self.assertIsNone(extract_svg_payload(svg))
        wrapped = embed_svg_payload(svg, self.payload)
        self.assertEqual(extract_svg_payload(wrapped), self.payload)
        self.assertIn(b'"generator":"eqrender"', wrapped)

    def test_malformed_svg_raises(self):
        with self.assertRaises(PayloadError):
            embed_svg_payload(b"<html></html>", self.payload)
        with self.assertRaises(PayloadError):
            inspect_svg(b"<svg")

    def test_svg_size_units(self):
        self.assertEqual(svg_size_pt(self.svg), (48.0, 18.0))
        px = b'<svg xmlns="http://www.w3.org/2000/svg" width="96px" height="48px"/>'
        self.assertEqual(svg_size_pt(px), (72.0, 36.0))
        mm = b'<svg xmlns="http://www.w3.org/2000/svg" width="25.4mm" height="12.7mm"/>'
        w, h = svg_size_pt(mm)
        self.assertAlmostEqual(w, 72.0, places=3)
        self.assertAlmostEqual(h, 36.0, places=3)


class StoreCarrierTests(unittest.TestCase):
    def test_store_round_trip_and_ordering(self):
        one = S.make_object(eq_id="eq_0123456789AB").to_payload()
        two = S.make_object(eq_id="eq_9ZZZZZZZZZZZ", kind="display").to_payload()
        xml = build_store_xml([two, one], config={"numbering": {"template": "({n})"}})
        self.assertIn("urn:formularly:equation:1", xml)
        # sorted by id: eq_012... before eq_9ZZ...
        self.assertLess(xml.index("eq_0123456789AB"), xml.index("eq_9ZZZZZZZZZZZ"))
        store = parse_store_xml(xml)
        self.assertFalse(store.legacy)
        self.assertEqual(store.version, 1)
        self.assertEqual(store.config, {"numbering": {"template": "({n})"}})
        self.assertEqual(len(store.equations), 2)
        self.assertEqual(store.equations[0], one)
        self.assertEqual(store.equations[1], two)
        self.assertEqual([i.code for i in store.issues if i.severity == "error"], [])

    def test_cdata_end_sequence_is_escaped(self):
        payload = S.make_object().to_payload()
        payload["latex"] = "x ]]> y"
        from equation_editor.formularly_object import EquationObject
        obj = EquationObject.from_payload(payload)
        obj.stamp()
        xml = build_store_xml([obj.to_payload()])
        self.assertIn("]]]]><![CDATA[>", xml)
        store = parse_store_xml(xml)
        self.assertEqual(store.equations[0]["latex"], "x ]]> y")

    def test_record_attribute_mismatch_is_reported(self):
        payload = S.make_object().to_payload()
        xml = build_store_xml([payload])
        broken = xml.replace(f'rev="{payload["rev"]}"', 'rev="99"', 1)
        store = parse_store_xml(broken)
        self.assertIn("store.attribute_mismatch", [i.code for i in store.issues])

    def test_missing_payload_element_is_reported(self):
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f'<feq:equations xmlns:feq="{C.FEO_NS}" version="1">'
            f'<feq:equation id="eq_0123456789AB" rev="1"></feq:equation>'
            "</feq:equations>"
        )
        store = parse_store_xml(xml)
        self.assertEqual(store.equations, [])
        self.assertIn("store.payload_missing", [i.code for i in store.issues])

    def test_wrong_root_is_rejected(self):
        with self.assertRaises(PayloadError):
            parse_store_xml('<foo xmlns="urn:other"/>')

    def test_legacy_meq_store_is_upgraded(self):
        ast = S.quadratic_ast()
        legacy = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<meq:equations xmlns:meq="urn:openmath:eq:1" version="1" generator="eqbridge/0.1">'
            "<meq:config><![CDATA[{\"numbering\":{\"template\":\"({n})\"}}]]></meq:config>"
            '<meq:equation id="eq_0123456789AB" kind="display" rev="3" source="editor" '
            'created="2026-01-01T00:00:00Z" updated="2026-01-02T00:00:00Z">'
            '<meq:hashes semantic="abc" format="def"/>'
            f"<meq:ast><![CDATA[{canonical_json(ast)}]]></meq:ast>"
            "<meq:latex>x = 1</meq:latex>"
            "<meq:style><![CDATA[{}]]></meq:style>"
            "<meq:numbering><![CDATA[{\"enabled\":true}]]></meq:numbering>"
            "</meq:equation>"
            '<meq:equation id="eq_9ZZZZZZZZZZZ" kind="display" rev="1" source="editor">'
            "<meq:latex>no ast</meq:latex>"
            "</meq:equation>"
            "</meq:equations>"
        )
        store = parse_store_xml(legacy)
        self.assertTrue(store.legacy)
        self.assertEqual(store.config, {"numbering": {"template": "({n})"}})
        self.assertEqual(len(store.equations), 1)
        payload = store.equations[0]
        self.assertEqual(payload["format"], C.PAYLOAD_FORMAT)
        self.assertEqual(payload["id"], "eq_0123456789AB")
        self.assertEqual(payload["rev"], 3)
        self.assertEqual(payload["source"], "editor")
        self.assertEqual(payload["numbering"], {"enabled": True})
        self.assertEqual(payload["latex"], "x = 1")
        self.assertEqual(payload["hashes"]["payload"], payload_hash(payload))
        rep = validate_payload(payload, strict=False)
        self.assertTrue(rep.ok, rep.to_dict())
        self.assertIn("render.missing", rep.warning_codes())
        codes = [i.code for i in store.issues]
        self.assertIn("store.legacy_record", codes)
        self.assertIn("store.legacy_no_ast", codes)

    def test_item_props_round_trip(self):
        xml = build_item_props_xml("{AAAA1111-2222-3333-4444-555566667777}")
        info = parse_item_props_xml(xml)
        self.assertEqual(info["item_id"], "{AAAA1111-2222-3333-4444-555566667777}")
        self.assertEqual(info["schemas"], [C.FEO_NS])


class BlobFinderTests(unittest.TestCase):
    def test_finds_payload_inside_opaque_bytes(self):
        payload = S.make_object().to_payload()
        raw = canonical_json(payload).encode("utf-8")
        blob = b"\xd0\xcf\x11\xe0" + b"\x00" * 32 + raw + b"\x00" * 16 + "Formularly.Equation".encode("utf-16-le")
        found = find_payload_blobs(blob)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0], payload)

    def test_finds_multiple_payloads_and_ignores_other_json(self):
        one = S.make_object(eq_id="eq_0123456789AB").to_payload()
        two = S.make_object(eq_id="eq_9ZZZZZZZZZZZ").to_payload()
        blob = (b"junk" + canonical_json(one).encode() + b"\x00"
                + b'{"other":1}' + canonical_json(two).encode())
        found = find_payload_blobs(blob)
        self.assertEqual({p["id"] for p in found}, {one["id"], two["id"]})
        self.assertEqual(find_payload_blobs(b'{"format":"formularly-equation"}'), [])
        self.assertEqual(find_payload_blobs(b"nothing here"), [])

    def test_finds_payload_with_many_objects_beyond_candidate_limit(self):
        children = [{"type": "char", "value": "x", "role": "variable"} for _ in range(300)]
        ast = {"version": 1, "type": "math", "style": "inline", "children": children}
        payload = S.make_object(ast=ast, kind="inline").to_payload()
        raw = canonical_json(payload).encode("utf-8")
        self.assertGreater(raw.count(b'{"'), 254)
        found = find_payload_blobs(b"\x00" * 16 + raw + b"\x00" * 8)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["id"], payload["id"])

    def test_svg_metadata_without_id_attribute_is_found(self):
        payload = S.make_object().to_payload()
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="48pt" height="18pt">'
            "<metadata>" + canonical_json(payload).replace("&", "&amp;").replace("<", "&lt;")
            + "</metadata><rect width=\"48\" height=\"18\"/></svg>"
        ).encode("utf-8")
        self.assertEqual(extract_svg_payload(svg), payload)

    def test_svg_metadata_with_our_id_but_wrong_content_raises(self):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="48pt" height="18pt">'
            f'<metadata id="{C.SVG_METADATA_ID}">{{"not":"a payload"}}</metadata></svg>'
        ).encode("utf-8")
        with self.assertRaises(PayloadError):
            inspect_svg(svg)

    def test_blob_has_progid(self):
        from equation_editor.formularly_object import blob_has_progid
        self.assertTrue(blob_has_progid(b"xxFormularly.Equationxx"))
        self.assertTrue(blob_has_progid("Formularly.Equation".encode("utf-16-le")))
        self.assertFalse(blob_has_progid(b"Equation.DSMT4"))

    def test_parse_payload_bytes(self):
        payload = S.make_object().to_payload()
        self.assertEqual(parse_payload_bytes(canonical_json(payload).encode("utf-8")), payload)
        with self.assertRaises(PayloadError):
            parse_payload_bytes(b"[1,2,3]")
        with self.assertRaises(PayloadError):
            parse_payload_bytes(b"{broken")


if __name__ == "__main__":
    unittest.main()
