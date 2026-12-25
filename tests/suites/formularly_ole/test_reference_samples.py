"""Checks against the measured Word/PowerPoint example documents.

The example documents are read from the sample folder when it is present;
the tests skip cleanly when the folder is not part of the tree.
They verify that the compound file reader accepts real Office-produced
embedded objects and that the writer reproduces equivalent containers.
"""
from __future__ import annotations

import struct
import unittest
import zipfile

import _support
from equation_editor.formularly_ole import cfb
from equation_editor.formularly_ole import oleobject as oo

DSMT_CLSID = "{0002CE03-0000-0000-C000-000000000046}"
EQUATION_NATIVE = "Equation Native"
DSMT_PROGID = "Equation.DSMT4"


def _embedded_objects(path):
    with zipfile.ZipFile(path) as archive:
        names = [name for name in archive.namelist()
                 if "/embeddings/" in name and name.endswith(".bin")]
        return [(name, archive.read(name)) for name in names]


class ReferenceSampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = _support.sample_dir()
        if cls.root is None:
            raise unittest.SkipTest("reference sample folder is not available")
        cls.samples = sorted(cls.root.glob("*.docx")) + sorted(cls.root.glob("*.pptx"))
        if not cls.samples:
            raise unittest.SkipTest("no sample documents found")

    def test_each_sample_has_one_embedded_object(self):
        for path in self.samples:
            with self.subTest(sample=path.name):
                objects = _embedded_objects(path)
                self.assertEqual(len(objects), 1)

    def test_parse_and_rewrite_sample_objects(self):
        for path in self.samples:
            with self.subTest(sample=path.name):
                name, data = _embedded_objects(path)[0]
                container = cfb.read_cfb(data)
                self.assertEqual(container.major_version, 3)
                self.assertEqual(container.sector_size, 512)
                streams = set(container.list_streams())
                self.assertTrue({"\x01CompObj", "\x01Ole", EQUATION_NATIVE} <= streams)
                report = container.validate()
                self.assertEqual(report["errors"], [])
                self.assertEqual(cfb.clsid_to_str(container.root_clsid), DSMT_CLSID)

                info = oo.decode_compobj(container.read_stream("\x01CompObj"))
                self.assertEqual(info.progid, DSMT_PROGID)
                self.assertEqual(info.clsid_str, DSMT_CLSID)
                self.assertFalse(info.is_formularly)
                ole = oo.decode_ole(container.read_stream("\x01Ole"))
                self.assertTrue(ole.embedded)
                # Word sets bit 3 (0x08); PowerPoint writes zero for the same
                # embedded object, so only the linked bit is meaningful.
                self.assertIn(ole.flags, (0, oo.OLE_FLAGS_EMBEDDED))
                if "\x03ObjInfo" in streams:
                    objinfo = oo.decode_objinfo(container.read_stream("\x03ObjInfo"))
                    self.assertEqual((objinfo.persist1, objinfo.cf, objinfo.persist2),
                                     (0, oo.ODT_CF_METAFILE, oo.ODT_QUERIED_EMF))

                native = container.read_stream(EQUATION_NATIVE)
                header_size, header_version, _cf, declared = struct.unpack_from("<HIHI", native, 0)
                self.assertEqual(header_size, 28)
                self.assertEqual(header_version, 0x00020000)
                self.assertEqual(declared + 28, len(native))

                # Rewriting through our writer preserves every stream.
                rewritten = container.to_bytes()
                again = cfb.read_cfb(rewritten)
                self.assertEqual(again.list_streams(), container.list_streams())
                for stream in container.list_streams():
                    self.assertEqual(again.read_stream(stream), container.read_stream(stream))
                self.assertEqual(again.root_clsid, container.root_clsid)
                self.assertEqual(again.validate()["errors"], [])

                # A foreign object is never reported as a Formularly object.
                self.assertFalse(oo.is_formularly_object(data))

    def test_document_parts_match_our_writer_assumptions(self):
        """The example packages use the part names our helpers produce."""
        for path in self.samples:
            with self.subTest(sample=path.name):
                name, _data = _embedded_objects(path)[0]
                self.assertRegex(name, r"^(word|ppt)/embeddings/oleObject\d+\.bin$")
                with zipfile.ZipFile(path) as archive:
                    content_types = archive.read("[Content_Types].xml").decode("utf-8")
                    self.assertIn("application/vnd.openxmlformats-officedocument.oleObject",
                                  content_types)
                    rels_names = [n for n in archive.namelist() if n.endswith(".rels")]
                    owning = [n for n in rels_names
                              if "/relationships/oleObject" in archive.read(n).decode("utf-8")]
                    self.assertTrue(owning, name)
                    self.assertTrue(any("embeddings/oleObject" in archive.read(n).decode("utf-8")
                                        for n in owning))


if __name__ == "__main__":
    unittest.main()
