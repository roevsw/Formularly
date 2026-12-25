"""Tests for the compound file reader and writer."""
from __future__ import annotations

import struct
import unittest

import _support  # noqa: F401  (sets up sys.path)
from equation_editor.formularly_ole import cfb


def _stream_bytes(size: int, seed: int = 0) -> bytes:
    return bytes(((i * 31 + seed * 17) & 0xFF) for i in range(size))


class ReadFixtureTests(unittest.TestCase):
    def test_handcrafted_fixture(self):
        data = _support.handcrafted_cfb()
        container = cfb.read_cfb(data)
        self.assertEqual(container.major_version, 3)
        self.assertEqual(container.sector_size, 512)
        self.assertEqual(container.list_streams(), ["Alpha", "Beta"])
        self.assertEqual(container.list_storages(), [])
        self.assertEqual(container.read_stream("Alpha"), b"Hello")
        self.assertEqual(len(container.read_stream("Beta")), 5000)
        self.assertEqual(container.stream_location("Alpha"), "mini")
        self.assertEqual(container.stream_location("Beta"), "regular")
        self.assertEqual(cfb.clsid_to_str(container.root_clsid),
                         "{44332211-6655-8877-99AA-BBCCDDEEFF00}")
        self.assertEqual(container.validate(strict=True), {"errors": [], "warnings": []})
        self.assertTrue(cfb.is_cfb(data))
        self.assertFalse(cfb.is_cfb(b"not a compound file"))

    def test_missing_stream_raises(self):
        container = cfb.read_cfb(_support.handcrafted_cfb())
        with self.assertRaises(KeyError):
            container.read_stream("Nope")
        with self.assertRaises(KeyError):
            container.entry("Nope")

    def test_root_and_entry_lookup(self):
        container = cfb.read_cfb(_support.handcrafted_cfb())
        self.assertEqual(container.entry("").object_type, cfb.OBJ_ROOT)
        beta = container.entry("Beta")
        self.assertEqual(beta.object_type, cfb.OBJ_STREAM)
        self.assertEqual(beta.stream_size, 5000)
        self.assertEqual([path for path, _ in container.walk()], ["", "Alpha", "Beta"])


class RoundTripTests(unittest.TestCase):
    def _make_tree(self):
        sizes = [0, 1, 2, 63, 64, 65, 127, 128, 511, 512, 4095, 4096, 4097, 9000]
        tree = {}
        for i, size in enumerate(sizes):
            tree["s%02d_%d" % (i, size)] = _stream_bytes(size, i)
        storage = cfb.Storage(name="Sub", clsid=bytes(range(16)), state_bits=0x1234)
        storage.add_stream("inner.bin", b"inner data " * 40)
        deep = storage.add_storage("Deep", clsid=bytes(range(16, 32)))
        deep.add_stream("x", b"deep")
        tree["Sub"] = storage
        return tree

    def test_roundtrip_version3(self):
        tree = self._make_tree()
        data = cfb.write_cfb(tree, root_clsid="{12345678-1234-5678-9ABC-DEF012345678}")
        container = cfb.read_cfb(data)
        self.assertEqual(container.major_version, 3)
        self.assertEqual(container.sector_size, 512)
        self.assertEqual(container.validate(strict=True), {"errors": [], "warnings": []})
        for name, value in tree.items():
            if isinstance(value, (bytes, bytearray)):
                self.assertEqual(container.read_stream(name), value, name)
        self.assertEqual(container.read_stream("Sub/inner.bin"), b"inner data " * 40)
        self.assertEqual(container.read_stream("Sub/Deep/x"), b"deep")
        self.assertEqual(container.get_clsid(""), cfb.clsid_from_str("{12345678-1234-5678-9ABC-DEF012345678}"))
        self.assertEqual(container.get_clsid("Sub"), bytes(range(16)))
        self.assertEqual(container.get_clsid("Sub/Deep"), bytes(range(16, 32)))
        self.assertEqual(container.entry("Sub").state_bits, 0x1234)
        self.assertEqual(container.list_storages(), ["Sub", "Sub/Deep"])

    def test_roundtrip_version4(self):
        tree = self._make_tree()
        data = cfb.write_cfb(tree, version=4)
        container = cfb.read_cfb(data)
        self.assertEqual(container.major_version, 4)
        self.assertEqual(container.sector_size, 4096)
        self.assertEqual(struct.unpack_from("<I", data, 0x28)[0] > 0, True)
        self.assertEqual(container.validate(strict=True), {"errors": [], "warnings": []})
        for name, value in tree.items():
            if isinstance(value, (bytes, bytearray)):
                self.assertEqual(container.read_stream(name), value, name)
        self.assertEqual(container.read_stream("Sub/Deep/x"), b"deep")

    def test_mini_stream_cutoff_boundary(self):
        for size, expected in ((4095, "mini"), (4096, "regular"), (4097, "regular"), (0, "empty")):
            data = cfb.write_cfb({"s": _stream_bytes(size)})
            container = cfb.read_cfb(data)
            self.assertEqual(container.read_stream("s"), _stream_bytes(size))
            self.assertEqual(container.stream_location("s"), expected, size)

    def test_zero_length_stream_start_sector(self):
        data = cfb.write_cfb({"empty": b""})
        container = cfb.read_cfb(data)
        self.assertEqual(container.entry("empty").start_sector, cfb.ENDOFCHAIN)
        self.assertEqual(container.read_stream("empty"), b"")
        self.assertEqual(container.validate(strict=True), {"errors": [], "warnings": []})

    def test_empty_root(self):
        data = cfb.write_cfb({})
        container = cfb.read_cfb(data)
        self.assertEqual(container.list_streams(), [])
        self.assertEqual(container.validate(strict=True), {"errors": [], "warnings": []})

    def test_deterministic_output(self):
        tree = self._make_tree()
        first = cfb.write_cfb(tree)
        second = cfb.write_cfb(tree)
        self.assertEqual(first, second)

    def test_to_bytes_roundtrip(self):
        original = cfb.read_cfb(_support.handcrafted_cfb())
        rewritten = original.to_bytes()
        again = cfb.read_cfb(rewritten)
        self.assertEqual(again.list_streams(), original.list_streams())
        for name in original.list_streams():
            self.assertEqual(again.read_stream(name), original.read_stream(name))
        self.assertEqual(again.root_clsid, original.root_clsid)
        self.assertEqual(again.validate(strict=True), {"errors": [], "warnings": []})

    def test_as_tree_preserves_structure(self):
        tree = self._make_tree()
        container = cfb.read_cfb(cfb.write_cfb(tree))
        rebuilt = container.as_tree()
        self.assertIsInstance(rebuilt, cfb.Storage)
        self.assertEqual(rebuilt.clsid, container.root_clsid)
        self.assertIn("Sub", rebuilt.children)
        self.assertEqual(rebuilt.children["Sub"].children["inner.bin"], b"inner data " * 40)
        self.assertEqual(container.validate(strict=True), {"errors": [], "warnings": []})


class NameAndTreeTests(unittest.TestCase):
    def test_name_ordering_key(self):
        # Shorter names sort first; equal lengths compare upper-cased code units.
        names = ["\x01Ole", "\x01CompObj", "\x03ObjInfo", "Equation Native"]
        ordered = sorted(names, key=cfb.cfb_name_key)
        self.assertEqual(ordered, ["\x01Ole", "\x01CompObj", "\x03ObjInfo", "Equation Native"])
        self.assertLess(cfb.cfb_name_key("beta"), cfb.cfb_name_key("Alpha"))
        self.assertLess(cfb.cfb_name_key("abc"), cfb.cfb_name_key("abcd"))
        self.assertEqual(cfb.cfb_name_key("ABC"), cfb.cfb_name_key("abc"))

    def test_name_limits(self):
        ok = "x" * 31
        data = cfb.write_cfb({ok: b"1", "\x01CompObj": b"2", "\x05SummaryInformation": b"3"})
        container = cfb.read_cfb(data)
        self.assertIn(ok, container.list_streams())
        self.assertIn("\x01CompObj", container.list_streams())
        self.assertIn("\x05SummaryInformation", container.list_streams())
        for bad in ("", "x" * 32, "a/b", "a\\b", "a:b", "a!b", "a\x00b"):
            with self.assertRaises(cfb.CFBError, msg=repr(bad)):
                cfb.write_cfb({bad: b"1"})
        with self.assertRaises(cfb.CFBError):
            cfb.write_cfb({"abc": b"1", "ABC": b"2"})
        with self.assertRaises(cfb.CFBError):
            cfb.write_cfb({"ok": object()})

    def test_many_entries_strict_tree(self):
        names = ["entry_%03d_%s" % (i, chr(65 + (i % 26)) * (i % 7 + 1)) for i in range(300)]
        tree = {name: ("value %d" % i).encode("utf-8") for i, name in enumerate(names)}
        data = cfb.write_cfb(tree)
        container = cfb.read_cfb(data)
        self.assertEqual(container.validate(strict=True), {"errors": [], "warnings": []})
        self.assertEqual(sorted(container.list_streams()), sorted(names))
        for name, value in tree.items():
            self.assertEqual(container.read_stream(name), value)

    def test_validation_detects_bad_tree(self):
        entries = [
            cfb.DirEntry(name="Root Entry", object_type=cfb.OBJ_ROOT, child=1),
            cfb.DirEntry(name="beta", object_type=cfb.OBJ_STREAM, color=cfb.COLOR_RED,
                         left=2, right=cfb.NOSTREAM),
            cfb.DirEntry(name="alpha", object_type=cfb.OBJ_STREAM, color=cfb.COLOR_RED),
        ]
        # beta (red) has a red child alpha: red-red is an error.
        errors, warnings = cfb._validate_rb_tree(entries, 1, "root")
        self.assertTrue(any("red child" in message for message in errors))
        # Ordering violation: alpha before beta.
        entries[2].name = "zzz"
        entries[1].left = 2
        errors, warnings = cfb._validate_rb_tree(entries, 1, "root")
        self.assertTrue(errors or warnings)


class LargeFileTests(unittest.TestCase):
    def test_difat_chain_version3(self):
        payload = _stream_bytes(1000, 3) * 9000  # 9,000,000 bytes
        data = cfb.write_cfb({"Big": payload, "tiny": b"ok"})
        num_fat = struct.unpack_from("<I", data, 0x2C)[0]
        first_difat = struct.unpack_from("<I", data, 0x44)[0]
        num_difat = struct.unpack_from("<I", data, 0x48)[0]
        self.assertGreater(num_fat, 109)
        self.assertNotEqual(first_difat, cfb.ENDOFCHAIN)
        self.assertGreaterEqual(num_difat, 1)
        container = cfb.read_cfb(data)
        self.assertEqual(container.read_stream("Big"), payload)
        self.assertEqual(container.read_stream("tiny"), b"ok")
        self.assertEqual(container.validate(strict=True), {"errors": [], "warnings": []})

    def test_large_stream_version4(self):
        payload = _stream_bytes(1000, 9) * 20000  # 20,000,000 bytes
        data = cfb.write_cfb({"Big": payload}, version=4)
        container = cfb.read_cfb(data)
        self.assertEqual(container.read_stream("Big"), payload)
        self.assertEqual(container.validate(strict=True), {"errors": [], "warnings": []})


class CorruptInputTests(unittest.TestCase):
    def test_rejects_bad_inputs(self):
        good = cfb.write_cfb({"a": b"x" * 5000})
        cases = [
            b"",
            b"short",
            b"\x00" * 600,
            good[:100],
            good + b"\x00",
            good[:0x1C] + b"\x00\x00" + good[0x1E:],
        ]
        for data in cases:
            with self.assertRaises(cfb.CFBError):
                cfb.read_cfb(data)

    def test_rejects_bad_header_fields(self):
        good = bytearray(cfb.write_cfb({"a": b"x" * 5000}))
        for offset, value in ((0x1C, 0x1234), (0x1E, 10), (0x20, 7)):
            bad = bytearray(good)
            struct.pack_into("<H", bad, offset, value)
            with self.assertRaises(cfb.CFBError):
                cfb.read_cfb(bytes(bad))

    def test_rejects_fat_cycle(self):
        data = bytearray(cfb.write_cfb({"Big": b"x" * 5000}))
        first_dir = struct.unpack_from("<I", data, 0x30)[0]
        dir_offset = 512 + first_dir * 512
        # Entry 1 is the stream; read its start sector and make the FAT link loop.
        start = struct.unpack_from("<I", data, dir_offset + 128 + 116)[0]
        fat_sector = struct.unpack_from("<I", data, 0x4C)[0]
        fat_offset = 512 + fat_sector * 512
        struct.pack_into("<I", data, fat_offset + start * 4, start)
        container = cfb.read_cfb(bytes(data))
        with self.assertRaises(cfb.CFBError):
            container.read_stream("Big")

    def test_rejects_directory_cycle(self):
        data = bytearray(cfb.write_cfb({"Big": b"x" * 5000}))
        first_dir = struct.unpack_from("<I", data, 0x30)[0]
        dir_offset = 512 + first_dir * 512
        struct.pack_into("<I", data, dir_offset + 76, 0)  # root child points at root
        with self.assertRaises(cfb.CFBError):
            cfb.read_cfb(bytes(data))


class ClsidTests(unittest.TestCase):
    def test_clsid_roundtrip(self):
        raw = bytes.fromhex("03ce020000000000c000000000000046")
        self.assertEqual(cfb.clsid_to_str(raw), "{0002CE03-0000-0000-C000-000000000046}")
        self.assertEqual(cfb.clsid_from_str("{0002CE03-0000-0000-C000-000000000046}"), raw)
        self.assertEqual(cfb.clsid_from_str("0002CE03-0000-0000-C000-000000000046"), raw)
        with self.assertRaises(ValueError):
            cfb.clsid_from_str("{too-short}")


if __name__ == "__main__":
    unittest.main()
