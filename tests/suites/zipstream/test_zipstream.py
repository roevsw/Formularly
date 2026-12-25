"""Tests for the streaming OOXML package reader and incremental patcher."""
from __future__ import annotations

import io
import json
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import tracemalloc
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
for _candidate in (ROOT, ROOT / "equation_editor" / "eqbridge"):
    if (_candidate / "zipstream").is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from equation_editor.zipstream import (  # noqa: E402
    CT_NAME,
    CT_NS,
    CT_RELS,
    CT_XML,
    METHOD_DEFLATED,
    METHOD_STORED,
    PR_NS,
    ZIP_EPOCH,
    ContentTypes,
    DuplicateEntryError,
    EncryptedEntryError,
    EntryNotFoundError,
    IntegrityError,
    OoxmlPackage,
    PackageFormatError,
    PackagePatcher,
    Relationships,
    SizeLimitError,
    UnsupportedCompressionError,
    ZipArchive,
    relative_target,
    rels_part_name,
    resolve_part_name,
    source_from_rels,
    validate_part_name,
)
from equation_editor.zipstream.format import decode_name  # noqa: E402

RT_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
RT_CUSTOM_XML = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml"
RT_CUSTOM_XML_PROPS = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps"
)
CT_CUSTOM_XML_PROPS = (
    "application/vnd.openxmlformats-officedocument.customXmlProperties+xml"
)


def _sample_bytes(size: int, seed: int = 1) -> bytes:
    return random.Random(seed).randbytes(size)


def _build_zip(path: Path, entries, *, compression=zipfile.ZIP_DEFLATED,
               compresslevel=None, comment: bytes = b"") -> Path:
    kwargs = {"compression": compression}
    if compresslevel is not None:
        kwargs["compresslevel"] = compresslevel
    with zipfile.ZipFile(path, "w", **kwargs) as zf:
        if comment:
            zf.comment = comment
        for item in entries:
            if isinstance(item, tuple) and len(item) == 2 and isinstance(item[1], bytes):
                name, data = item
                zf.writestr(name, data)
            else:
                name, data, method = item
                zf.writestr(name, data, compress_type=method)
    return path


CT_TEMPLATE = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    f'<Types xmlns="{CT_NS}">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    "</Types>"
).encode("utf-8")

RELS_TEMPLATE = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    f'<Relationships xmlns="{PR_NS}">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/>'
    "</Relationships>"
).encode("utf-8")

DOC_TEMPLATE = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    "<w:body><w:p><w:r><w:t>Hello package</w:t></w:r></w:p>"
    '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:body></w:document>'
).encode("utf-8")


def _build_docx(path: Path) -> Path:
    return _build_zip(
        path,
        [
            (CT_NAME, CT_TEMPLATE),
            ("_rels/.rels", RELS_TEMPLATE),
            ("word/document.xml", DOC_TEMPLATE),
        ],
        compresslevel=1,
    )


def _raw_record(archive: ZipArchive, name: str) -> bytes:
    entry = archive.get(name)
    return archive._read_at(entry.local_header_offset, entry.local_record_length)


class ZipReaderTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_basic_metadata_and_streaming(self):
        payload = b"0123456789abcdef" * 5000
        path = _build_zip(self.tmp / "pkg.zip", [
            ("word/document.xml", b"<w:document/>" * 50),
            ("word/media/data.bin", payload, zipfile.ZIP_STORED),
            ("empty.txt", b""),
            ("folder/", b""),
        ])
        with ZipArchive(path, chunk_size=4096) as archive:
            self.assertEqual(
                archive.names(),
                ["word/document.xml", "word/media/data.bin", "empty.txt"],
            )
            self.assertEqual(archive.names(include_dirs=True)[-1], "folder/")
            self.assertTrue(archive.has("word/media/data.bin"))
            self.assertFalse(archive.has("missing"))
            info = archive.get("word/media/data.bin")
            self.assertEqual(info.file_size, len(payload))
            self.assertEqual(info.compress_type, METHOD_STORED)
            self.assertEqual(archive.read_bytes("word/media/data.bin"), payload)
            self.assertEqual(archive.read_bytes("empty.txt"), b"")
            self.assertEqual(archive.read_bytes("folder/"), b"")
            chunks = list(archive.iter_chunks("word/media/data.bin", chunk_size=4096))
            self.assertTrue(all(len(c) <= 4096 for c in chunks))
            self.assertEqual(b"".join(chunks), payload)
            # Partial reads across internal chunk boundaries.
            with archive.open_stream("word/media/data.bin", chunk_size=4096) as stream:
                first = stream.read(7)
                second = stream.read(5000)
                rest = stream.read()
            self.assertEqual(first + second + rest, payload)
            report = archive.verify()
            self.assertTrue(report["ok"])
            self.assertEqual(report["entries"], 3)
            self.assertEqual(report["bytes"], len(payload) + len(b"<w:document/>" * 50))
            with self.assertRaises(EntryNotFoundError):
                archive.get("nope")

    def test_limits(self):
        path = _build_zip(self.tmp / "limits.zip", [
            ("big.bin", b"\0" * (2 * 1024 * 1024)),
            ("small.bin", b"x" * 100),
        ])
        with ZipArchive(path, max_entry_size=1024 * 1024) as archive:
            with self.assertRaises(SizeLimitError):
                archive.read_bytes("big.bin")
            self.assertEqual(archive.read_bytes("small.bin"), b"x" * 100)
            report = archive.verify()
            self.assertFalse(report["ok"])
            self.assertTrue(any("big.bin" in e for e in report["errors"]))
        with ZipArchive(path) as archive:
            with self.assertRaises(SizeLimitError):
                archive.read_bytes("big.bin", max_bytes=1024)
            report = archive.verify(max_total_size=1024 * 1024)
            self.assertFalse(report["ok"])

    def test_crc_and_truncation_detection(self):
        path = _build_zip(self.tmp / "crc.zip", [
            ("data.bin", _sample_bytes(4096, 7)),
            ("other.txt", b"hello" * 100),
        ])
        with ZipArchive(path) as archive:
            entry = archive.get("data.bin")
            data_offset = entry.data_offset
        raw = bytearray(path.read_bytes())
        raw[data_offset + entry.compress_size // 2] ^= 0xFF
        corrupt = self.tmp / "corrupt.zip"
        corrupt.write_bytes(bytes(raw))
        with ZipArchive(corrupt) as archive:
            report = archive.verify()
            self.assertFalse(report["ok"])
            self.assertTrue(report["errors"])
            with self.assertRaises(IntegrityError):
                archive.read_bytes("data.bin")
            self.assertEqual(archive.read_bytes("other.txt"), b"hello" * 100)
        truncated = self.tmp / "truncated.zip"
        truncated.write_bytes(path.read_bytes()[:-5])
        with self.assertRaises(PackageFormatError):
            ZipArchive(truncated)

    def test_unsupported_compression_encryption_duplicates(self):
        bz = self.tmp / "bz.zip"
        with zipfile.ZipFile(bz, "w", compression=zipfile.ZIP_BZIP2) as zf:
            zf.writestr("x.bin", b"hello world" * 10)
        with ZipArchive(bz) as archive:
            with self.assertRaises(UnsupportedCompressionError):
                archive.read_bytes("x.bin")
            self.assertFalse(archive.verify()["ok"])

        plain = _build_zip(self.tmp / "plain.zip", [("a.txt", b"aaa")])
        raw = bytearray(plain.read_bytes())
        with ZipArchive(plain) as archive:
            local_off = archive.get("a.txt").local_header_offset
        central_off = raw.rfind(b"PK\x01\x02")
        struct.pack_into("<H", raw, local_off + 6, 1)
        struct.pack_into("<H", raw, central_off + 8, 1)
        enc = self.tmp / "enc.zip"
        enc.write_bytes(bytes(raw))
        with self.assertRaises(EncryptedEntryError):
            ZipArchive(enc)

        dup = self.tmp / "dup.zip"
        with zipfile.ZipFile(dup, "w") as zf:
            with warnings_ignored():
                zf.writestr("same.txt", b"one")
                zf.writestr("same.txt", b"two")
        with self.assertRaises(DuplicateEntryError):
            ZipArchive(dup)

    def test_data_descriptor_archives(self):
        class NonSeekable:
            def __init__(self):
                self.buf = io.BytesIO()

            def write(self, data):
                return self.buf.write(data)

            def flush(self):
                self.buf.flush()

            def seekable(self):
                return False

            def tell(self):
                return self.buf.tell()

            def getvalue(self):
                return self.buf.getvalue()

        sink = NonSeekable()
        with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("a.txt", b"alpha" * 500)
            zf.writestr("b.txt", b"beta" * 500)
        data = sink.getvalue()
        self.assertGreaterEqual(data.count(b"PK\x07\x08"), 1)
        path = self.tmp / "descriptor.zip"
        path.write_bytes(data)
        with ZipArchive(path) as archive:
            for entry in archive.entries:
                self.assertTrue(entry.has_data_descriptor)
                self.assertTrue(entry.flags & 0x0008)
            before_b = _raw_record(archive, "b.txt")
            self.assertEqual(archive.read_bytes("a.txt"), b"alpha" * 500)
            self.assertTrue(archive.verify()["ok"])
        with PackagePatcher(path) as pkg:
            pkg.write_bytes("a.txt", b"changed")
            pkg.write_bytes("c.txt", b"new")
            pkg.commit()
        with ZipArchive(path) as archive:
            self.assertEqual(archive.read_bytes("a.txt"), b"changed")
            self.assertEqual(archive.read_bytes("b.txt"), b"beta" * 500)
            self.assertEqual(_raw_record(archive, "b.txt"), before_b)
            self.assertTrue(archive.verify()["ok"])
        with zipfile.ZipFile(path) as zf:
            self.assertIsNone(zf.testzip())
            self.assertEqual(zf.read("c.txt"), b"new")

    def test_extract_safety(self):
        path = self.tmp / "extract.zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("good/inside.txt", b"ok")
            zf.writestr("../escape.txt", b"bad")
            zf.writestr("/absolute.txt", b"bad")
        dest = self.tmp / "out"
        with ZipArchive(path) as archive:
            written = archive.extract("good/inside.txt", dest)
            self.assertEqual(written.read_bytes(), b"ok")
            with self.assertRaises(FileExistsError):
                archive.extract("good/inside.txt", dest)
            self.assertEqual(archive.extract("good/inside.txt", dest, overwrite=True).read_bytes(), b"ok")
            with self.assertRaises(ValueError):
                archive.extract("../escape.txt", dest)
            with self.assertRaises(ValueError):
                archive.extract("/absolute.txt", dest)
            with self.assertRaises(ValueError):
                archive.extract_all(self.tmp / "out2")
        self.assertFalse((self.tmp / "escape.txt").exists())

    def test_name_decoding_helpers(self):
        raw = "caf\u00e9.txt".encode("cp437")
        self.assertEqual(decode_name(raw, 0), "caf\u00e9.txt")
        self.assertEqual(decode_name("caf\u00e9.txt".encode("utf-8"), 0x0800), "caf\u00e9.txt")
        utf8 = "\u00e9quation.svg".encode("utf-8")
        extra = struct.pack("<HHBI", 0x7075, 5 + len(utf8), 1,
                            zlib.crc32(b"plain.txt") & 0xFFFFFFFF) + utf8
        self.assertEqual(decode_name(b"plain.txt", 0, extra), "\u00e9quation.svg")

    def test_empty_archive(self):
        path = self.tmp / "empty.zip"
        with zipfile.ZipFile(path, "w"):
            pass
        with ZipArchive(path) as archive:
            self.assertEqual(archive.names(), [])
            self.assertTrue(archive.verify()["ok"])
        target = self.tmp / "empty_out.zip"
        pkg = PackagePatcher()
        pkg.write_bytes("a.txt", b"a")
        pkg.commit(target)
        pkg.close()
        with ZipArchive(target) as archive:
            self.assertEqual(archive.read_bytes("a.txt"), b"a")


class warnings_ignored:
    """Silence zipfile's duplicate-name warning inside the test process."""

    def __enter__(self):
        import warnings
        self._ctx = warnings.catch_warnings()
        self._ctx.__enter__()
        warnings.simplefilter("ignore")
        return self

    def __exit__(self, exc_type, exc, tb):
        return self._ctx.__exit__(exc_type, exc, tb)


class PatcherTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_untouched_entries_copied_verbatim_and_deterministic(self):
        source = _build_zip(
            self.tmp / "source.docx",
            [
                ("word/document.xml", b"<w:document>" + b"x" * 4000 + b"</w:document>"),
                ("word/media/image1.bin", _sample_bytes(8192, 3)),
                ("stored.bin", b"stored payload" * 100, zipfile.ZIP_STORED),
                ("empty.txt", b""),
                ("folder/", b""),
            ],
            compresslevel=1,
        )
        with ZipArchive(source) as archive:
            originals = {
                e.name: (_raw_record(archive, e.name), e.crc32, e.compress_size,
                         e.date_time, e.extra, e.flags)
                for e in archive.entries
            }
        out_a = self.tmp / "out_a.docx"
        out_b = self.tmp / "out_b.docx"
        for out in (out_a, out_b):
            pkg = PackagePatcher(source)
            self.assertFalse(pkg.write_bytes("stored.bin", b"stored payload" * 100))
            self.assertTrue(pkg.changes().is_empty)
            pkg.write_bytes("word/media/equation1.svg", b"<svg>equation</svg>")
            pkg.write_bytes("word/document.xml", b"<w:document>patched</w:document>")
            diff = pkg.changes()
            self.assertEqual(diff.added, ("word/media/equation1.svg",))
            self.assertEqual(diff.modified, ("word/document.xml",))
            self.assertEqual(diff.removed, ())
            pkg.commit(out)
            pkg.close()
        self.assertEqual(out_a.read_bytes(), out_b.read_bytes())
        with ZipArchive(out_a) as archive:
            self.assertTrue(archive.verify()["ok"])
            self.assertEqual(
                archive.names(include_dirs=True),
                ["word/document.xml", "word/media/image1.bin", "stored.bin",
                 "empty.txt", "folder/", "word/media/equation1.svg"],
            )
            for name in ("word/media/image1.bin", "stored.bin", "empty.txt", "folder/"):
                entry = archive.get(name)
                raw, crc, comp, date_time, extra, flags = originals[name]
                self.assertEqual(_raw_record(archive, name), raw)
                self.assertEqual(entry.crc32, crc)
                self.assertEqual(entry.compress_size, comp)
                self.assertEqual(entry.date_time, date_time)
                self.assertEqual(entry.flags, flags)
            self.assertEqual(archive.get("word/document.xml").date_time, ZIP_EPOCH)
            self.assertEqual(archive.get("word/media/equation1.svg").date_time, ZIP_EPOCH)
            self.assertEqual(archive.read_bytes("word/document.xml"),
                             b"<w:document>patched</w:document>")
        with zipfile.ZipFile(out_a) as zf:
            self.assertIsNone(zf.testzip())
            self.assertIn("word/media/equation1.svg", zf.namelist())

    def test_noop_commit_does_not_rewrite(self):
        source = _build_zip(self.tmp / "noop.zip", [("a.txt", b"aaa"), ("b.txt", b"bbb")])
        before = source.read_bytes()
        pkg = PackagePatcher(source)
        self.assertFalse(pkg.write_bytes("a.txt", b"aaa"))
        self.assertFalse(pkg.write_stream("b.txt", io.BytesIO(b"bbb")))
        self.assertTrue(pkg.changes().is_empty)
        target = pkg.commit()
        self.assertEqual(target, source)
        self.assertEqual(source.read_bytes(), before)
        pkg.close()
        # changed and reverted content is also a no-op
        pkg = PackagePatcher(source)
        self.assertTrue(pkg.write_bytes("a.txt", b"changed"))
        self.assertFalse(pkg.write_bytes("a.txt", b"aaa"))
        self.assertTrue(pkg.changes().is_empty)
        pkg.close()
        self.assertEqual(source.read_bytes(), before)

    def test_add_modify_delete_and_continue_after_commit(self):
        source = _build_zip(self.tmp / "edit.zip", [
            ("a.txt", b"aaa"), ("b.txt", b"bbb"), ("c.txt", b"ccc"),
        ])
        pkg = PackagePatcher(source)
        pkg.write_bytes("a.txt", b"AAA")
        pkg.delete("c.txt")
        pkg.write_bytes("d.txt", b"ddd")
        self.assertEqual(pkg.changes().modified, ("a.txt",))
        self.assertEqual(pkg.changes().removed, ("c.txt",))
        self.assertEqual(pkg.changes().added, ("d.txt",))
        self.assertEqual(pkg.read_bytes("a.txt"), b"AAA")
        self.assertEqual(pkg.read_bytes("d.txt"), b"ddd")
        self.assertEqual(pkg.names(), ["a.txt", "b.txt", "d.txt"])
        self.assertFalse(pkg.has("c.txt"))
        with self.assertRaises(EntryNotFoundError):
            pkg.read_bytes("c.txt")
        pkg.commit()
        self.assertTrue(pkg.changes().is_empty)
        with ZipArchive(source) as archive:
            self.assertEqual(archive.names(), ["a.txt", "b.txt", "d.txt"])
            self.assertEqual(archive.read_bytes("a.txt"), b"AAA")
        # continue editing with the same patcher instance
        pkg.write_bytes("a.txt", b"again")
        pkg.delete("d.txt")
        pkg.write_bytes("e.txt", b"eee")
        pkg.commit()
        pkg.close()
        with ZipArchive(source) as archive:
            self.assertTrue(archive.verify()["ok"])
            self.assertEqual(archive.names(), ["a.txt", "b.txt", "e.txt"])
            self.assertEqual(archive.read_bytes("a.txt"), b"again")
        self.assertFalse(pkg.delete("does-not-exist"))

    def test_failure_during_write_rolls_back(self):
        source = _build_zip(self.tmp / "rollback.zip", [("a.txt", b"aaa"), ("b.txt", b"bbb")])
        before = source.read_bytes()
        pkg = PackagePatcher(source)
        pkg.write_bytes("a.txt", b"changed")
        pkg.write_bytes("new.txt", b"new")
        with mock.patch.object(ZipArchive, "copy_range", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                pkg.commit()
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["rollback.zip"])
        # the staged edit survives and can be committed once the failure clears
        pkg.commit()
        pkg.close()
        with ZipArchive(source) as archive:
            self.assertEqual(archive.read_bytes("a.txt"), b"changed")
            self.assertEqual(archive.read_bytes("new.txt"), b"new")

    def test_verification_failure_rolls_back(self):
        source = _build_zip(self.tmp / "verify_fail.zip", [
            ("a.txt", b"aaa"), ("payload.bin", _sample_bytes(2048, 5)),
        ])
        raw = bytearray(source.read_bytes())
        with ZipArchive(source) as archive:
            entry = archive.get("payload.bin")
            data_offset = entry.data_offset
        raw[data_offset + entry.compress_size // 2] ^= 0xFF
        source.write_bytes(bytes(raw))
        corrupted = source.read_bytes()
        pkg = PackagePatcher(source)
        pkg.write_bytes("a.txt", b"changed")
        with self.assertRaises(IntegrityError):
            pkg.commit(verify=True)
        self.assertEqual(source.read_bytes(), corrupted)
        self.assertEqual([p.name for p in self.tmp.iterdir()], ["verify_fail.zip"])
        # without verification the patcher still writes the requested change
        pkg.commit(verify=False)
        pkg.close()
        with ZipArchive(source) as archive:
            self.assertEqual(archive.read_bytes("a.txt"), b"changed")

    def test_failure_during_replace_rolls_back(self):
        source = _build_zip(self.tmp / "replace_fail.zip", [("a.txt", b"aaa")])
        before = source.read_bytes()
        pkg = PackagePatcher(source)
        pkg.write_bytes("a.txt", b"bbb")
        with mock.patch("equation_editor.zipstream.patcher.os.replace", side_effect=OSError("locked")):
            with self.assertRaises(OSError):
                pkg.commit()
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual([p.name for p in self.tmp.iterdir()], ["replace_fail.zip"])
        pkg.commit()
        pkg.close()
        self.assertEqual(ZipArchive(source).read_bytes("a.txt"), b"bbb")

    def test_from_bytes_and_file_helpers(self):
        source = _build_zip(self.tmp / "bytes.zip", [("a.txt", b"aaa"), ("b.txt", b"bbb")])
        data = source.read_bytes()
        out = self.tmp / "bytes_out.zip"
        pkg = PackagePatcher.from_bytes(data)
        pkg.write_bytes("a.txt", b"AAA")
        pkg.write_bytes("c.txt", b"ccc")
        self.assertEqual(pkg.read_bytes("a.txt"), b"AAA")
        self.assertEqual(b"".join(pkg.iter_chunks("c.txt")), b"ccc")
        self.assertEqual(b"".join(pkg.iter_chunks("b.txt", chunk_size=1024)), b"bbb")
        payload = self.tmp / "payload.bin"
        payload.write_bytes(_sample_bytes(30000, 9))
        pkg.write_file("media/payload.bin", payload)
        extracted = pkg.read_file("media/payload.bin", self.tmp / "out" / "payload.bin")
        self.assertEqual(extracted.read_bytes(), payload.read_bytes())
        pkg.commit(out)
        pkg.close()
        with ZipArchive(out) as archive:
            self.assertTrue(archive.verify()["ok"])
            self.assertEqual(archive.read_bytes("a.txt"), b"AAA")
            self.assertEqual(archive.read_bytes("media/payload.bin"), payload.read_bytes())
        with self.assertRaises(ValueError):
            PackagePatcher().commit()

    def test_comment_preserved_and_changed(self):
        source = _build_zip(self.tmp / "comment.zip", [("a.txt", b"aaa")], comment=b"source comment")
        pkg = PackagePatcher(source)
        pkg.write_bytes("a.txt", b"bbb")
        pkg.commit()
        with ZipArchive(source) as archive:
            self.assertEqual(archive.comment, b"source comment")
        pkg.set_comment("updated")
        self.assertTrue(pkg.changes().comment_changed)
        self.assertFalse(pkg.changes().is_empty)
        pkg.commit()
        pkg.close()
        with ZipArchive(source) as archive:
            self.assertEqual(archive.comment, b"updated")
        with zipfile.ZipFile(source) as zf:
            self.assertEqual(zf.comment, b"updated")

    def test_extra_fields_preserved(self):
        source = self.tmp / "extra.zip"
        with zipfile.ZipFile(source, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            info = zipfile.ZipInfo("with-extra.txt", date_time=(2021, 5, 4, 3, 2, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.extra = struct.pack("<HH", 0xCAFE, 3) + b"abc"
            zf.writestr(info, b"extra payload" * 50)
            zf.writestr("other.txt", b"other")
        with ZipArchive(source) as archive:
            self.assertEqual(archive.get("with-extra.txt").extra, struct.pack("<HH", 0xCAFE, 3) + b"abc")
            raw_before = _raw_record(archive, "with-extra.txt")
        with PackagePatcher(source) as pkg:
            pkg.write_bytes("other.txt", b"changed")
            pkg.commit()
        with ZipArchive(source) as archive:
            self.assertEqual(archive.get("with-extra.txt").extra, struct.pack("<HH", 0xCAFE, 3) + b"abc")
            self.assertEqual(_raw_record(archive, "with-extra.txt"), raw_before)
            self.assertEqual(archive.get("with-extra.txt").date_time, (2021, 5, 4, 3, 2, 0))
        with zipfile.ZipFile(source) as zf:
            self.assertIsNone(zf.testzip())

    def test_unicode_names_and_validation(self):
        source = _build_zip(self.tmp / "unicode.zip", [("word/document.xml", b"<x/>")])
        name = "word/\u5a92\u4f53/\u00e9quation.svg"
        pkg = PackagePatcher(source)
        pkg.write_bytes(name, b"<svg/>")
        pkg.commit()
        pkg.close()
        with ZipArchive(source) as archive:
            entry = archive.get(name)
            self.assertTrue(entry.flags & 0x0800)
            self.assertEqual(entry.raw_name, name.encode("utf-8"))
            self.assertEqual(archive.read_bytes(name), b"<svg/>")
        with zipfile.ZipFile(source) as zf:
            self.assertIn(name, zf.namelist())
        for bad in ("", "/abs.txt", "../up.txt", "a/../b.txt", "a\\b.txt", "dir/", "a//b"):
            with self.assertRaises(ValueError, msg=bad):
                validate_part_name(bad)
        self.assertEqual(validate_part_name("word/document.xml"), "word/document.xml")

    def test_zip64_forced_and_read(self):
        forced = self.tmp / "forced64.zip"
        pkg = PackagePatcher(zip64_limit=100, zip64_count_limit=2)
        pkg.write_bytes("a.txt", b"a" * 500)
        pkg.write_bytes("b.txt", b"b" * 50)
        pkg.write_bytes("c.txt", b"c" * 50)
        pkg.commit(forced)
        pkg.close()
        raw = forced.read_bytes()
        self.assertIn(b"PK\x06\x06", raw)
        self.assertIn(b"PK\x06\x07", raw)
        with ZipArchive(forced) as archive:
            self.assertTrue(archive.verify()["ok"])
            sizes = {e.name: e.zip64_sizes for e in archive.entries}
            self.assertTrue(sizes["a.txt"])
        with zipfile.ZipFile(forced) as zf:
            self.assertIsNone(zf.testzip())
            self.assertEqual(zf.read("a.txt"), b"a" * 500)
        with PackagePatcher(forced, zip64_limit=100, zip64_count_limit=2) as pkg:
            pkg.write_bytes("b.txt", b"B" * 60)
            pkg.write_bytes("d.txt", b"d" * 200)
            pkg.commit()
        with zipfile.ZipFile(forced) as zf:
            self.assertEqual(zf.read("b.txt"), b"B" * 60)
            self.assertEqual(len(zf.read("d.txt")), 200)
            self.assertIsNone(zf.testzip())

        # Archive written with a forced ZIP64 local header by the stdlib.
        py64 = self.tmp / "py64.zip"
        with zipfile.ZipFile(py64, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            with zf.open("big.bin", "w", force_zip64=True) as fh:
                fh.write(b"x" * 100000)
            zf.writestr("other.txt", b"other")
        with ZipArchive(py64) as archive:
            self.assertTrue(archive.verify()["ok"])
            self.assertEqual(len(archive.read_bytes("big.bin")), 100000)
        with PackagePatcher(py64) as pkg:
            pkg.write_bytes("other.txt", b"changed")
            pkg.commit()
        with zipfile.ZipFile(py64) as zf:
            self.assertEqual(len(zf.read("big.bin")), 100000)
            self.assertEqual(zf.read("other.txt"), b"changed")
            self.assertIsNone(zf.testzip())

    def test_staged_spill_threshold_and_cleanup(self):
        source = _build_zip(self.tmp / "spill.zip", [("a.txt", b"aaa")])
        spill_root = self.tmp / "staging"
        pkg = PackagePatcher(source, spill_threshold=1024, temp_dir=spill_root)
        payload = _sample_bytes(40000, 11)
        pkg.write_bytes("big.bin", payload)
        part = pkg._staged["big.bin"]
        self.assertIsNone(part.data)
        self.assertIsNotNone(part.spill_path)
        self.assertTrue(part.spill_path.exists())
        pkg.commit()
        self.assertIsNone(pkg._spill_dir)
        pkg.close()
        self.assertEqual(list(spill_root.iterdir()), [])
        with ZipArchive(source) as archive:
            self.assertEqual(archive.read_bytes("big.bin"), payload)
            self.assertTrue(archive.verify()["ok"])

    def test_memory_bounded_streaming_patch(self):
        source = self.tmp / "large.docx"
        large = _sample_bytes(3 * 1024 * 1024, 21)
        small_doc = b"<w:document>" + b"<w:p/>" * 5000 + b"</w:document>"
        with zipfile.ZipFile(source, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("word/document.xml", small_doc)
            zf.writestr("word/media/image1.bin", large)

        def chunks():
            rng = random.Random(22)
            for _ in range(48):
                yield rng.randbytes(64 * 1024)

        tracemalloc.start()
        try:
            pkg = PackagePatcher(source, spill_threshold=256 * 1024,
                                 temp_dir=self.tmp / "spill-temp")
            pkg.write_stream("word/media/image2.bin", chunks())
            pkg.write_bytes("word/document.xml", b"<w:document>patched</w:document>")
            pkg.commit(verify=True)
            current, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        pkg.close()
        self.assertLess(peak, 3 * 1024 * 1024)
        self.assertLess(current, 1024 * 1024)
        with ZipArchive(source) as archive:
            self.assertTrue(archive.verify()["ok"])
            self.assertEqual(len(archive.read_bytes("word/media/image2.bin")), 48 * 65536)
            self.assertEqual(archive.read_bytes("word/media/image1.bin"), large)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["large.docx", "spill-temp"])
        self.assertEqual(list((self.tmp / "spill-temp").iterdir()), [])


class OoxmlTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_path_helpers(self):
        self.assertEqual(rels_part_name("word/document.xml"), "word/_rels/document.xml.rels")
        self.assertEqual(rels_part_name(""), "_rels/.rels")
        self.assertEqual(source_from_rels("word/_rels/document.xml.rels"), "word/document.xml")
        self.assertEqual(source_from_rels("_rels/.rels"), "")
        self.assertIsNone(source_from_rels("word/other.xml"))
        self.assertEqual(resolve_part_name("word/document.xml", "media/image1.png"),
                         "word/media/image1.png")
        self.assertEqual(resolve_part_name("", "word/document.xml"), "word/document.xml")
        self.assertEqual(relative_target("word/document.xml", "word/media/image1.png"),
                         "media/image1.png")

    def test_content_types_relationships_and_media_insert(self):
        path = _build_docx(self.tmp / "media.docx")
        with ZipArchive(path) as archive:
            doc_raw = _raw_record(archive, "word/document.xml")
            rels_raw = _raw_record(archive, "_rels/.rels")
        png = b"\x89PNG\r\n\x1a\n" + _sample_bytes(64, 4)
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><text>E=mc2</text></svg>'
        pkg = OoxmlPackage(path)
        ct = pkg.content_types()
        self.assertEqual(ct.content_type("word/document.xml"),
                         "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml")
        self.assertEqual(ct.content_type("WORD/DOCUMENT.XML"), ct.content_type("word/document.xml"))
        ct.ensure_default("png", "image/png")
        ct.ensure_default("svg", "image/svg+xml")
        ct.ensure_default("xml", CT_XML)
        ct.ensure_override("/customXml/item5.xml", CT_XML)
        ct.ensure_override("/customXml/itemProps5.xml", CT_CUSTOM_XML_PROPS)
        self.assertEqual(ct.content_type("word/media/equation1.png"), "image/png")
        pkg.write_bytes("word/media/equation1.png", png)
        pkg.write_bytes("word/media/equation1.svg", svg)
        pkg.write_bytes("customXml/item5.xml",
                        b'<?xml version="1.0" encoding="UTF-8"?><meq:equations xmlns:meq="urn:openmath:eq:1"/>')
        pkg.write_bytes("customXml/itemProps5.xml",
                        b'<?xml version="1.0" encoding="UTF-8"?>'
                        b'<ds:datastoreItem xmlns:ds="http://schemas.openxmlformats.org/officeDocument/2006/customXml" '
                        b'ds:itemID="{11111111-2222-3333-4444-555555555555}"/>')
        doc_rels = pkg.rels("word/document.xml")
        rid_png = doc_rels.ensure_part_rel(RT_IMAGE, "word/media/equation1.png")
        rid_svg = doc_rels.ensure_part_rel(RT_IMAGE, "word/media/equation1.svg")
        rid_custom = doc_rels.ensure_part_rel(RT_CUSTOM_XML, "customXml/item5.xml")
        self.assertEqual(doc_rels.resolve_part(rid_png), "word/media/equation1.png")
        self.assertEqual(doc_rels.resolve_part(rid_custom), "customXml/item5.xml")
        item_rels = pkg.rels("customXml/item5.xml")
        item_rels.ensure(RT_CUSTOM_XML_PROPS, "itemProps5.xml")
        self.assertEqual(pkg.next_free_name("word/media/equation{n}.png"), "word/media/equation2.png")
        self.assertEqual(pkg.validate(), {"errors": [], "warnings": []})
        self.assertEqual(doc_rels.find(type_=RT_IMAGE)[0]["id"], rid_png)
        # ensure is idempotent
        self.assertEqual(doc_rels.ensure_part_rel(RT_IMAGE, "word/media/equation1.png"), rid_png)
        diff = pkg.changes()
        self.assertIn("word/media/equation1.png", diff.added)
        self.assertIn("word/_rels/document.xml.rels", diff.added)
        pkg.commit()
        pkg.close()
        with ZipArchive(path) as archive:
            self.assertTrue(archive.verify()["ok"])
            self.assertEqual(_raw_record(archive, "word/document.xml"), doc_raw)
            self.assertEqual(_raw_record(archive, "_rels/.rels"), rels_raw)
            self.assertEqual(archive.read_bytes("word/media/equation1.svg"), svg)
            types = archive.read_bytes(CT_NAME)
            self.assertIn(b'Extension="svg"', types)
            root = __import__("xml.etree.ElementTree", fromlist=["fromstring"]).fromstring(types)
            self.assertEqual(root.tag, f"{{{CT_NS}}}Types")
            rels_root = __import__("xml.etree.ElementTree", fromlist=["fromstring"]).fromstring(
                archive.read_bytes("word/_rels/document.xml.rels"))
            self.assertEqual(rels_root.tag, f"{{{PR_NS}}}Relationships")
        with OoxmlPackage(path) as reopened:
            self.assertEqual(reopened.validate()["errors"], [])
            self.assertEqual(reopened.content_types().content_type("word/media/equation1.png"), "image/png")
            self.assertEqual(reopened.rels("word/document.xml").resolve_part(rid_svg),
                             "word/media/equation1.svg")
            # remove helpers
            self.assertTrue(reopened.content_types().remove_override("/customXml/item5.xml"))
            self.assertFalse(reopened.content_types().remove_override("/customXml/item5.xml"))
            rels = reopened.rels("word/document.xml")
            self.assertTrue(rels.remove(rid_svg))
            self.assertEqual(rels.remove_target("media/equation1.png"), 1)

    def test_validate_reports_problems(self):
        path = self.tmp / "broken.docx"
        _build_zip(path, [
            (CT_NAME, CT_TEMPLATE),
            ("_rels/.rels", RELS_TEMPLATE),
            ("word/document.xml", DOC_TEMPLATE),
            ("word/media/orphan.bin", b"data"),
            ("word/_rels/broken.xml.rels",
             b'<?xml version="1.0"?><Relationships xmlns="' + PR_NS.encode() + b'">'
             b'<Relationship Id="rId9" Type="x" Target="missing.xml"/></Relationships>'),
            ("word/doctype.xml",
             b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e "boom">]><x>&e;</x>'),
        ])
        with OoxmlPackage(path) as pkg:
            report = pkg.validate()
            errors = "\n".join(report["errors"])
            self.assertIn("no content type for part /word/media/orphan.bin", errors)
            self.assertIn("missing.xml", errors)
            self.assertIn("DTD", errors)
            with self.assertRaises(PackageFormatError):
                pkg.read_xml("word/doctype.xml")

    def test_read_write_xml_and_add_part(self):
        path = _build_docx(self.tmp / "xml.docx")
        with OoxmlPackage(path) as pkg:
            root = pkg.read_xml("word/document.xml")
            ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            self.assertEqual(root.tag, ns + "document")
            body = root.find(ns + "body")
            paragraph = body.find(ns + "p")
            run = paragraph.find(ns + "r")
            text = run.find(ns + "t")
            text.text = "Changed text"
            pkg.write_xml("word/document.xml", root)
            pkg.write_bytes("word/extra.xml", b"<?xml version=\"1.0\"?><extra/>")
            pkg.content_types().ensure_override("/word/extra.xml", CT_XML)
            pkg.add_part("word/media/logo.png", b"PNG", content_type="image/png")
            self.assertEqual(pkg.content_types().content_type("word/media/logo.png"), "image/png")
            pkg.commit()
        with ZipArchive(path) as archive:
            self.assertIn(b"Changed text", archive.read_bytes("word/document.xml"))
            self.assertTrue(archive.verify()["ok"])
        with OoxmlPackage(path) as pkg:
            self.assertEqual(pkg.validate()["errors"], [])

    def test_relationships_external_and_errors(self):
        path = _build_docx(self.tmp / "rels.docx")
        with OoxmlPackage(path) as pkg:
            rels = pkg.rels("word/document.xml")
            rid = rels.add("http://example.com/hyperlink", "https://example.com", "External")
            self.assertIsNone(rels.resolve_part(rid))
            self.assertEqual(rels.items()[-1]["target_mode"], "External")
            pkg.commit()
        with ZipArchive(path) as archive:
            self.assertTrue(archive.verify()["ok"])
        bad = self.tmp / "badct.zip"
        _build_zip(bad, [(CT_NAME, b"<not-types/>"), ("a.txt", b"a")])
        with OoxmlPackage(bad) as pkg:
            self.assertTrue(pkg.validate()["errors"])


class CliTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def _run(self, *args):
        env = dict(os.environ)
        existing = env.get("PYTHONPATH")
        env["PYTHONPATH"] = str(ROOT) + (os.pathsep + existing if existing else "")
        return subprocess.run(
            [sys.executable, "-m", "equation_editor.zipstream", *args],
            cwd=str(ROOT), env=env, capture_output=True, encoding="utf-8",
        )

    def test_cli_round_trip(self):
        source = _build_docx(self.tmp / "cli.docx")
        result = self._run("inspect", str(source))
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["entries"], 3)
        result = self._run("verify", str(source))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["ok"])

        new_part = self.tmp / "equation.svg"
        new_part.write_bytes(b"<svg/>")
        out = self.tmp / "cli_out.docx"
        result = self._run("replace", str(source), "word/media/equation.svg",
                           str(new_part), "--output", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["changes"]["added"], ["word/media/equation.svg"])
        result = self._run("diff", str(source), str(out))
        self.assertEqual(result.returncode, 1)
        diff = json.loads(result.stdout)
        self.assertEqual(diff["added"], ["word/media/equation.svg"])
        result = self._run("diff", str(out), str(out))
        self.assertEqual(result.returncode, 0)
        self.assertTrue(json.loads(result.stdout)["identical"])

        dest = self.tmp / "extracted"
        result = self._run("extract", str(out), str(dest), "--part", "word/document.xml")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((dest / "word/document.xml").exists())


@unittest.skipUnless(__import__("importlib").util.find_spec("lxml"), "lxml not installed")
class CompatTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_streaming_package_edits_and_preserves_untouched(self):
        from lxml import etree
        from equation_editor.zipstream.compat import StreamingPackage

        path = _build_docx(self.tmp / "compat.docx")
        with ZipArchive(path) as archive:
            rels_raw = _raw_record(archive, "_rels/.rels")
        pkg = StreamingPackage(path)
        root = pkg.root("word/document.xml")
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        body = root.find(ns + "body")
        p = etree.SubElement(body, ns + "p")
        r = etree.SubElement(p, ns + "r")
        t = etree.SubElement(r, ns + "t")
        t.text = "Added paragraph"
        pkg.content_types().ensure_default("svg", "image/svg+xml")
        pkg.write_bytes("word/media/equation1.svg", b"<svg/>")
        rels = pkg.rels("word/document.xml")
        rid = rels.ensure_part_rel(RT_IMAGE, "word/media/equation1.svg")
        self.assertEqual(rels.resolve_part(rid), "word/media/equation1.svg")
        data = pkg.save()
        self.assertTrue(data.startswith(b"PK"))
        pkg.close()
        with ZipArchive(path) as archive:
            self.assertTrue(archive.verify()["ok"])
            self.assertIn(b"Added paragraph", archive.read_bytes("word/document.xml"))
            self.assertEqual(_raw_record(archive, "_rels/.rels"), rels_raw)
            self.assertIn("word/media/equation1.svg", archive.names())
        # load_bytes, create_xml and in-place save
        pkg2 = StreamingPackage()
        pkg2.load_bytes(data)
        self.assertTrue(pkg2.has("word/document.xml"))
        new_root = etree.Element("{urn:test}root")
        pkg2.create_xml("customXml/item1.xml", new_root)
        pkg2.content_types().ensure_override("/customXml/item1.xml", CT_XML)
        self.assertEqual(pkg2.validate()["errors"], [])
        pkg2.save(path)
        pkg2.close()
        with ZipArchive(path) as archive:
            self.assertTrue(archive.verify()["ok"])
            self.assertIn(b"urn:test", archive.read_bytes("customXml/item1.xml"))
        # write_bytes invalidates a cached tree
        pkg3 = StreamingPackage(path)
        pkg3.root("word/document.xml")
        pkg3.write_bytes("word/document.xml", b"<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\"/>")
        self.assertIn(b"<w:document", pkg3.read_bytes("word/document.xml"))
        pkg3.close()


if __name__ == "__main__":
    unittest.main()
