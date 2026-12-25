from __future__ import annotations

import io
import os
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402,F401

from equation_editor.eqguard.errors import ArchiveError, ExtractionError
from equation_editor.eqguard.limits import ArchiveLimits
from equation_editor.eqguard.ziputil import (
    bounded_package_from_parts, open_package, rels_part_name, resolve_target,
    safe_extract, source_from_rels, validate_part_name,
)


def zip_bytes(entries, compression=zipfile.ZIP_DEFLATED, compresslevel=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=compression) as zf:
        for name, data in entries:
            if isinstance(data, str):
                data = data.encode("utf-8")
            if isinstance(name, zipfile.ZipInfo):
                zf.writestr(name, data)
            else:
                zf.writestr(name, data)
    return buf.getvalue()


def patch_flag(data: bytes, flag_offset: int, value: int) -> bytes:
    out = bytearray(data)
    pos = 0
    while True:
        idx = out.find(b"PK\x03\x04", pos)
        if idx < 0:
            break
        out[idx + 6:idx + 8] = struct.pack("<H", value)
        pos = idx + 4
    pos = 0
    while True:
        idx = out.find(b"PK\x01\x02", pos)
        if idx < 0:
            break
        out[idx + 8:idx + 10] = struct.pack("<H", value)
        pos = idx + 4
    return bytes(out)


def patch_uncompressed_size(data: bytes, size: int) -> bytes:
    out = bytearray(data)
    local = out.find(b"PK\x03\x04")
    out[local + 22:local + 26] = struct.pack("<I", size)
    central = out.find(b"PK\x01\x02")
    out[central + 24:central + 28] = struct.pack("<I", size)
    return bytes(out)


class OpenPackageTests(unittest.TestCase):
    def test_reads_clean_package_in_order(self):
        raw = zip_bytes([("b.txt", b"bee"), ("a.txt", b"ay"), ("dir/c.txt", "c")])
        pkg = open_package(raw)
        self.assertEqual(pkg.names(), ["b.txt", "a.txt", "dir/c.txt"])
        self.assertEqual(pkg.read("a.txt"), b"ay")
        self.assertEqual(pkg.read_bytes("dir/c.txt"), b"c")
        self.assertTrue(pkg.has("b.txt"))
        self.assertFalse(pkg.has("zzz"))
        self.assertEqual(pkg.stats.files, 3)
        self.assertEqual(pkg.stats.uncompressed_bytes, 6)
        with self.assertRaises(KeyError):
            pkg.read("missing")

    def test_reads_from_path_and_file_object(self):
        raw = zip_bytes([("a.txt", b"x")])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "in.zip"
            path.write_bytes(raw)
            self.assertEqual(open_package(path).read("a.txt"), b"x")
            self.assertEqual(open_package(str(path)).read("a.txt"), b"x")
        self.assertEqual(open_package(io.BytesIO(raw)).read("a.txt"), b"x")

    def test_invalid_archive(self):
        for data in (b"", b"not a zip", b"PK\x03\x04garbage"):
            with self.assertRaises(ArchiveError) as ctx:
                open_package(data)
            self.assertEqual(ctx.exception.code, "zip.invalid")
        with self.assertRaises(ArchiveError) as ctx:
            open_package(12345)
        self.assertEqual(ctx.exception.code, "zip.invalid_input")

    def test_entry_count_limit(self):
        raw = zip_bytes([(f"f{i}.txt", b"x") for i in range(5)])
        with self.assertRaises(ArchiveError) as ctx:
            open_package(raw, ArchiveLimits(max_entries=3))
        self.assertEqual(ctx.exception.code, "zip.too_many_entries")

    def test_entry_and_total_size_limits(self):
        raw = zip_bytes([("big.bin", b"A" * 5000)])
        with self.assertRaises(ArchiveError) as ctx:
            open_package(raw, ArchiveLimits(max_entry_bytes=1000))
        self.assertEqual(ctx.exception.code, "zip.entry_too_large")
        raw = zip_bytes([("a.bin", b"A" * 800), ("b.bin", b"B" * 800)])
        with self.assertRaises(ArchiveError) as ctx:
            open_package(raw, ArchiveLimits(max_total_bytes=1000))
        self.assertEqual(ctx.exception.code, "zip.package_too_large")
        with self.assertRaises(ArchiveError) as ctx:
            open_package(raw, ArchiveLimits(max_archive_bytes=10))
        self.assertEqual(ctx.exception.code, "zip.package_too_large")

    def test_compression_ratio_bomb(self):
        raw = zip_bytes([("bomb.bin", b"\x00" * (2 * 1024 * 1024))])
        with self.assertRaises(ArchiveError) as ctx:
            open_package(raw, ArchiveLimits(max_compression_ratio=50,
                                            ratio_check_min_bytes=1024))
        self.assertEqual(ctx.exception.code, "zip.compression_ratio")

    def test_lying_uncompressed_size_header(self):
        raw = zip_bytes([("a.txt", b"A" * 2000)])
        larger = patch_uncompressed_size(raw, 5000)
        with self.assertRaises(ArchiveError) as ctx:
            open_package(larger)
        self.assertEqual(ctx.exception.code, "zip.size_mismatch")
        smaller = patch_uncompressed_size(raw, 100)
        with self.assertRaises(ArchiveError) as ctx:
            open_package(smaller)
        self.assertIn(ctx.exception.code, ("zip.crc", "zip.invalid", "zip.size_mismatch"))

    def test_encrypted_entry_is_refused(self):
        raw = patch_flag(zip_bytes([("a.txt", b"secret")]), 0, 1)
        with self.assertRaises(ArchiveError) as ctx:
            open_package(raw)
        self.assertEqual(ctx.exception.code, "zip.encrypted")

    def test_unsupported_compression_method(self):
        info = zipfile.ZipInfo("a.txt", date_time=(2020, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_BZIP2
        raw = zip_bytes([(info, b"A" * 200)])
        with self.assertRaises(ArchiveError) as ctx:
            open_package(raw)
        self.assertEqual(ctx.exception.code, "zip.unsupported_compression")
        pkg = open_package(raw, ArchiveLimits(allow_unsupported_compression=True))
        self.assertEqual(pkg.read("a.txt"), b"A" * 200)

    def test_duplicate_entries_are_refused(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("word/document.xml", b"<a/>")
            zf.writestr("Word/Document.xml", b"<b/>")
        with self.assertRaises(ArchiveError) as ctx:
            open_package(buf.getvalue())
        self.assertEqual(ctx.exception.code, "zip.duplicate_entry")


class PartNameTests(unittest.TestCase):
    def test_valid_names(self):
        for name in ("[Content_Types].xml", "_rels/.rels", "word/document.xml",
                     "word/media/image1.png", "customXml/itemProps1.xml",
                     "ppt/slides/_rels/slide1.xml.rels", "docProps/thumbnail.jpeg",
                     "word/media/a b.svg"):
            self.assertEqual(validate_part_name(name), name)

    def test_unsafe_names_are_refused(self):
        bad = [
            "", "../evil.txt", "a/../../b", "/abs.txt", "a\\b", "C:/x", "a//b",
            "./a", "a/./b", "nul.txt", "NUL", "COM1", "lpt9.log", "a ", "a.",
            "a./b", "a:b", "a<b", "a>b", "a|b", "a?b", "a*b", 'a"b',
            "a\x00b", "a\x1fb", "a\x7fb", "%2e%2e/x", "a%2fb", "a%5cb",
            "x" * 300, "/".join(["d"] * 20),
        ]
        for name in bad:
            with self.assertRaises(ArchiveError, msg=repr(name)) as ctx:
                validate_part_name(name)
            self.assertIn(ctx.exception.code, ("zip.unsafe_path", "zip.name_too_long",
                                               "zip.path_too_deep"), name)

    def test_directory_names(self):
        self.assertEqual(validate_part_name("word/", allow_dir=True), "word/")
        with self.assertRaises(ArchiveError):
            validate_part_name("word/")
        with self.assertRaises(ArchiveError):
            validate_part_name("../", allow_dir=True)

    def test_package_rejects_traversal_entry(self):
        raw = zip_bytes([("../evil.txt", b"x")])
        with self.assertRaises(ArchiveError) as ctx:
            open_package(raw)
        self.assertEqual(ctx.exception.code, "zip.unsafe_path")


class RelationshipTests(unittest.TestCase):
    def test_rels_helpers(self):
        self.assertEqual(rels_part_name("word/document.xml"), "word/_rels/document.xml.rels")
        self.assertEqual(rels_part_name(""), "_rels/.rels")
        self.assertEqual(source_from_rels("word/_rels/document.xml.rels"), "word/document.xml")
        self.assertEqual(source_from_rels("_rels/.rels"), "")
        self.assertIsNone(source_from_rels("word/_rels/bad.txt"))

    def test_resolve_valid_targets(self):
        self.assertEqual(resolve_target("word/document.xml", "media/image1.png"),
                         "word/media/image1.png")
        self.assertEqual(resolve_target("word/document.xml", "/word/media/image1.png"),
                         "word/media/image1.png")
        self.assertEqual(resolve_target("word/document.xml", "../customXml/item1.xml"),
                         "customXml/item1.xml")
        self.assertEqual(resolve_target("", "word/document.xml"), "word/document.xml")
        self.assertIsNone(resolve_target("word/document.xml", "https://example.org/x",
                                         allow_external=True))

    def test_resolve_refuses_escapes_and_schemes(self):
        cases = {
            "../../etc/passwd": "rel.path_traversal",
            "../..": "rel.path_traversal",
            "http://example.org/x": "rel.unsafe_scheme",
            "file:///etc/passwd": "rel.unsafe_scheme",
            "javascript:alert(1)": "rel.unsafe_scheme",
            "//server/share/x": "rel.unsafe_target",
            "a\\b": "rel.unsafe_target",
            "target?x=1": "rel.invalid_target",
            "target#frag": "rel.invalid_target",
            "": "rel.empty_target",
            " target": "rel.invalid_target",
            "%2e%2e/%2e%2e/etc/passwd": "rel.path_traversal",
            "a%5cb": "rel.unsafe_target",
        }
        for target, code in cases.items():
            with self.assertRaises(ArchiveError, msg=target) as ctx:
                resolve_target("word/document.xml", target)
            self.assertEqual(ctx.exception.code, code, target)


class ExtractTests(unittest.TestCase):
    def _package(self):
        return open_package(zip_bytes([
            ("word/document.xml", b"<doc/>"),
            ("word/media/image1.png", b"PNGDATA"),
            ("customXml/item1.xml", b"<x/>"),
        ]))

    def test_extract_creates_nested_dirs_and_writes_bytes(self):
        pkg = self._package()
        with tempfile.TemporaryDirectory() as tmp:
            dest = safe_extract(pkg, "word/media/image1.png", tmp)
            self.assertEqual(dest.read_bytes(), b"PNGDATA")
            self.assertTrue(dest.is_relative_to(Path(tmp).resolve()))
            with self.assertRaises(ExtractionError) as ctx:
                safe_extract(pkg, "word/media/image1.png", tmp)
            self.assertEqual(ctx.exception.code, "extract.exists")
            dest2 = safe_extract(pkg, "word/media/image1.png", tmp, overwrite=True)
            self.assertEqual(dest2.read_bytes(), b"PNGDATA")

    def test_extract_missing_part_and_bad_package(self):
        pkg = self._package()
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ExtractionError) as ctx:
                safe_extract(pkg, "word/nope.xml", tmp)
            self.assertEqual(ctx.exception.code, "extract.missing_part")
            with self.assertRaises(ExtractionError) as ctx:
                safe_extract("not a package", "a", tmp)
            self.assertEqual(ctx.exception.code, "extract.invalid_package")

    def test_extract_refuses_symlink_escape(self):
        pkg = self._package()
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside"
            outside.mkdir()
            root = Path(tmp) / "root"
            root.mkdir()
            try:
                (root / "word").symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks are not available")
            with self.assertRaises(ExtractionError) as ctx:
                safe_extract(pkg, "word/document.xml", root)
            self.assertEqual(ctx.exception.code, "extract.symlink")
            self.assertFalse((outside / "document.xml").exists())

    def test_extract_refuses_symlink_target(self):
        pkg = self._package()
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp) / "outside.txt"
            outside.write_bytes(b"keep")
            root = Path(tmp) / "root"
            (root / "word").mkdir(parents=True)
            try:
                (root / "word" / "document.xml").symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest("symlinks are not available")
            with self.assertRaises(ExtractionError) as ctx:
                safe_extract(pkg, "word/document.xml", root, overwrite=True)
            self.assertEqual(ctx.exception.code, "extract.symlink")
            self.assertEqual(outside.read_bytes(), b"keep")

    def test_bounded_package_from_parts(self):
        pkg = bounded_package_from_parts({"a/b.txt": b"hello"})
        self.assertEqual(pkg.read("a/b.txt"), b"hello")
        with self.assertRaises(ArchiveError):
            bounded_package_from_parts({"../escape": b"x"})
        with self.assertRaises(ArchiveError):
            bounded_package_from_parts({"a": b"x" * 100}, ArchiveLimits(max_entry_bytes=10))


class SymlinkEntryTests(unittest.TestCase):
    def test_symlink_entry_is_refused(self):
        info = zipfile.ZipInfo("word/link", date_time=(2020, 1, 1, 0, 0, 0))
        info.external_attr = (0o120777 << 16)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(info, b"/etc/passwd")
        with self.assertRaises(ArchiveError) as ctx:
            open_package(buf.getvalue())
        self.assertEqual(ctx.exception.code, "zip.symlink_entry")


if __name__ == "__main__":
    unittest.main()
