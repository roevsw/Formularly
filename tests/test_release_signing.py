"""Tests for formularly_release.py: checksums, manifests and signature inspection."""
from __future__ import annotations

import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_signing_support as support
from release_signing_support import fr


class TemporaryDirectoryTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.dist = self.root / "dist"
        self.dist.mkdir()

    def populate(self) -> None:
        support.make_pe(self.dist / "Formularly-0.3.0.6-win-x64.exe")
        support.write_bytes(
            self.dist / "Formularly-0.3.0.6-linux-x64.AppImage",
            b"\x7fELF" + b"appimage-body" * 10,
        )
        support.write_bytes(
            self.dist / "formularly-0.3.0.6-source.tar.gz",
            b"\x1f\x8b" + b"gzip-body" * 8,
        )
        support.write_bytes(
            self.dist / "formularly-0.3.0.6-py3-none-any.whl",
            b"PK\x03\x04" + b"wheel-body" * 5,
        )
        nested = self.dist / "documents"
        support.write_text(nested / "read me ü.txt", "nested file\n")


class ChecksumTests(TemporaryDirectoryTestCase):
    def test_checksums_roundtrip_and_verification(self):
        self.populate()
        result = support.run_tool("checksums", self.dist)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SHA256SUMS: 5 file(s)", result.stdout)
        self.assertIn("SHA512SUMS: 5 file(s)", result.stdout)

        lines = (self.dist / "SHA256SUMS").read_bytes().decode("utf-8").splitlines()
        self.assertEqual(len(lines), 5)
        for line in lines:
            digest, separator, name = line.split(" ", 2)[0], line[64:66], line[66:]
            self.assertEqual(separator, "  ")
            target = self.dist / name
            self.assertTrue(target.is_file(), name)
            self.assertEqual(digest, support.sha256_bytes(target.read_bytes()))

        entries, problems = fr.parse_checksum_file(self.dist / "SHA256SUMS", "sha256")
        self.assertEqual(problems, [])
        self.assertEqual(len(entries), 5)

        report_path = self.root / "report.json"
        verify = support.run_tool("verify", self.dist, "--json", report_path)
        self.assertEqual(verify.returncode, 0, verify.stdout + verify.stderr)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        self.assertTrue(any(c["name"] == "checksums:SHA256SUMS" and c["status"] == "ok" for c in report["checks"]))
        self.assertTrue(any(c["name"] == "checksums:SHA512SUMS" and c["status"] == "ok" for c in report["checks"]))

    def test_tamper_missing_and_extra_files_fail_verification(self):
        self.populate()
        support.run_tool("checksums", self.dist)
        target = self.dist / "formularly-0.3.0.6-py3-none-any.whl"
        target.write_bytes(target.read_bytes() + b"x")
        result = support.run_tool("verify", self.dist)
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAILED", result.stdout)
        self.assertIn("mismatch", result.stdout)

        target.write_bytes(b"PK\x03\x04" + b"wheel-body" * 5)
        extra = self.dist / "extra.bin"
        extra.write_bytes(b"extra")
        result = support.run_tool("verify", self.dist)
        self.assertEqual(result.returncode, 1)
        self.assertIn("not listed", result.stdout)
        result = support.run_tool("verify", self.dist, "--allow-extra")
        self.assertEqual(result.returncode, 0, result.stdout)

        extra.unlink()
        (self.dist / "formularly-0.3.0.6-source.tar.gz").unlink()
        result = support.run_tool("verify", self.dist)
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing", result.stdout)

    def test_metadata_and_signature_files_are_excluded(self):
        support.write_bytes(self.dist / "a.bin", b"alpha")
        support.write_bytes(self.dist / "RELEASE.json", b"{}")
        support.write_bytes(self.dist / "SHA256SUMS", b"stale")
        support.write_bytes(self.dist / "SHA512SUMS.asc", b"sig")
        support.write_bytes(self.dist / "a.bin.sig", b"sig")
        support.write_bytes(self.dist / "a.bin.minisig", b"sig")
        support.write_bytes(self.dist / ".DS_Store", b"junk")
        support.write_bytes(self.dist / "Thumbs.db", b"junk")
        names = [name for name, _ in fr.iter_artifacts(self.dist)]
        self.assertEqual(names, ["a.bin"])

    def test_exclude_patterns(self):
        support.write_bytes(self.dist / "a.bin", b"a")
        support.write_bytes(self.dist / "skip.tmp", b"b")
        support.write_bytes(self.dist / "sub" / "keep.txt", b"c")
        support.write_bytes(self.dist / "sub" / "drop.tmp", b"d")
        names = [name for name, _ in fr.iter_artifacts(self.dist, ["*.tmp"])]
        self.assertEqual(names, ["a.bin", "sub/keep.txt"])
        names = [name for name, _ in fr.iter_artifacts(self.dist, ["sub/*.txt"])]
        self.assertEqual(names, ["a.bin", "skip.tmp", "sub/drop.tmp"])
        support.run_tool("checksums", self.dist, "--exclude", "*.tmp")
        lines = (self.dist / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)

    def test_malformed_checksum_lines_and_path_traversal(self):
        support.write_bytes(self.dist / "a.bin", b"alpha")
        digest = support.sha256_bytes(b"alpha")
        sums = self.dist / "SHA256SUMS"
        sums.write_text(
            "\n".join(
                [
                    f"{digest}  a.bin",
                    "",
                    "not-a-checksum",
                    f"{'0' * 64}  ../escape.bin",
                    f"{'0' * 64}  /abs.bin",
                    f"{'0' * 10}  short.bin",
                    f"{digest}  a.bin",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        _entries, problems = fr.parse_checksum_file(sums, "sha256")
        self.assertGreaterEqual(len(problems), 6)
        result = fr.verify_checksum_file(self.dist, sums, "sha256", fr.iter_artifacts(self.dist))
        self.assertFalse(result["ok"])
        cli = support.run_tool("verify", self.dist)
        self.assertEqual(cli.returncode, 1)
        self.assertIn("malformed", cli.stdout)

    def test_checksum_file_with_backslashes_rejected(self):
        sums = self.dist / "SHA256SUMS"
        sums.write_text(f"{'0' * 64}  sub\\file.bin\n", encoding="utf-8")
        _entries, problems = fr.parse_checksum_file(sums, "sha256")
        self.assertTrue(problems)

    def test_empty_directory_errors(self):
        result = support.run_tool("checksums", self.dist)
        self.assertEqual(result.returncode, 2)
        self.assertIn("no release files", result.stderr)
        verify = support.run_tool("verify", self.dist)
        self.assertEqual(verify.returncode, 1)

    def test_checksums_only_mode(self):
        self.populate()
        support.run_tool("checksums", self.dist)
        result = support.run_tool("verify", self.dist, "--checksums-only")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("signatures:coverage", result.stdout)

    def test_cli_help_version_and_unknown_command(self):
        help_result = support.run_tool("--help")
        self.assertEqual(help_result.returncode, 0)
        self.assertIn("checksums", help_result.stdout)
        version = support.run_tool("--version")
        self.assertEqual(version.returncode, 0)
        self.assertIn(fr.TOOL_VERSION, version.stdout)
        unknown = support.run_tool("not-a-command")
        self.assertEqual(unknown.returncode, 2)


class ManifestTests(TemporaryDirectoryTestCase):
    def test_manifest_generation_fields_and_verification(self):
        support.make_pe(self.dist / "Formularly-0.3.0.6-win-x64.exe")
        support.make_fake_dmg(self.dist / "Formularly-0.3.0.6-mac-arm64.dmg")
        support.write_bytes(
            self.dist / "Formularly-0.3.0.6-linux-x64.AppImage",
            b"\x7fELF" + b"body",
        )
        support.write_bytes(
            self.dist / "Formularly-0.3.0.6-mac-universal.pkg",
            b"xar!" + b"pkg",
        )
        support.write_bytes(
            self.dist / "formularly-0.3.0.6-py3-none-any.whl", b"PK\x03\x04whl"
        )
        support.run_tool("checksums", self.dist)
        env = {"SOURCE_DATE_EPOCH": "1700000000"}
        result = support.run_tool(
            "manifest",
            self.dist,
            "--product-version",
            "0.3.0.6",
            "--commit",
            "deadbeef",
            "--source-url",
            "https://example.invalid/formularly-0.3.0.6",
            "--notes",
            "release build",
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads((self.dist / "RELEASE.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["schema"], fr.SCHEMA)
        self.assertEqual(manifest["product"], "Formularly")
        self.assertEqual(manifest["version"], "0.3.0.6")
        self.assertEqual(manifest["created"], "2023-11-14T22:13:20Z")
        self.assertEqual(manifest["source"]["commit"], "deadbeef")
        self.assertEqual(manifest["source"]["url"], "https://example.invalid/formularly-0.3.0.6")
        self.assertEqual(manifest["source"]["notes"], "release build")
        self.assertEqual(len(manifest["checksum_files"]), 2)
        by_name = {entry["name"]: entry for entry in manifest["files"]}
        self.assertEqual(by_name["Formularly-0.3.0.6-win-x64.exe"]["kind"], "windows-executable")
        self.assertEqual(by_name["Formularly-0.3.0.6-win-x64.exe"]["platform"], "windows")
        self.assertEqual(by_name["Formularly-0.3.0.6-win-x64.exe"]["arch"], "x64")
        self.assertEqual(by_name["Formularly-0.3.0.6-win-x64.exe"]["inspection"]["format"], "pe")
        self.assertFalse(by_name["Formularly-0.3.0.6-win-x64.exe"]["inspection"]["signed"])
        self.assertEqual(by_name["Formularly-0.3.0.6-mac-arm64.dmg"]["kind"], "macos-disk-image")
        self.assertEqual(by_name["Formularly-0.3.0.6-mac-arm64.dmg"]["arch"], "arm64")
        self.assertEqual(by_name["Formularly-0.3.0.6-mac-universal.pkg"]["arch"], "universal")
        self.assertEqual(by_name["Formularly-0.3.0.6-linux-x64.AppImage"]["kind"], "linux-appimage")
        self.assertEqual(by_name["Formularly-0.3.0.6-linux-x64.AppImage"]["inspection"]["format"], "elf")
        self.assertEqual(by_name["formularly-0.3.0.6-py3-none-any.whl"]["kind"], "python-wheel")
        for entry in manifest["files"]:
            target = self.dist / entry["name"]
            self.assertEqual(entry["sha256"], support.sha256_bytes(target.read_bytes()))
            self.assertEqual(entry["size"], target.stat().st_size)

        verify = support.run_tool("verify", self.dist, "--require-manifest")
        self.assertEqual(verify.returncode, 0, verify.stdout)
        self.assertIn("manifest:RELEASE.json", verify.stdout)

    def test_manifest_detects_tamper_extra_and_missing(self):
        support.write_bytes(self.dist / "a.bin", b"alpha")
        support.write_bytes(self.dist / "b.bin", b"beta")
        support.run_tool("checksums", self.dist)
        support.run_tool("manifest", self.dist)
        (self.dist / "a.bin").write_bytes(b"changed")
        result = support.run_tool("verify", self.dist)
        self.assertEqual(result.returncode, 1)
        self.assertIn("manifest:RELEASE.json", result.stdout)

        (self.dist / "a.bin").write_bytes(b"alpha")
        support.run_tool("checksums", self.dist)
        support.run_tool("manifest", self.dist)
        support.write_bytes(self.dist / "c.bin", b"gamma")
        result = support.run_tool("verify", self.dist)
        self.assertEqual(result.returncode, 1)
        self.assertIn("not listed", result.stdout)
        result = support.run_tool("verify", self.dist, "--allow-extra")
        self.assertEqual(result.returncode, 0, result.stdout)

        (self.dist / "c.bin").unlink()
        (self.dist / "b.bin").unlink()
        result = support.run_tool("verify", self.dist)
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing", result.stdout)

    def test_manifest_requires_checksum_files(self):
        support.write_bytes(self.dist / "a.bin", b"alpha")
        result = support.run_tool("manifest", self.dist)
        self.assertEqual(result.returncode, 2)
        self.assertIn("no checksum files", result.stderr)

    def test_manifest_signature_state_change_detection(self):
        support.make_pe(self.dist / "app.exe")
        support.run_tool("checksums", self.dist)
        support.run_tool("manifest", self.dist)
        manifest = json.loads((self.dist / "RELEASE.json").read_text(encoding="utf-8"))
        entry = manifest["files"][0]
        self.assertFalse(entry["inspection"]["signed"])
        # Simulate a manifest that recorded a signed binary; the unsigned file no longer matches.
        entry["inspection"]["signed"] = True
        (self.dist / "RELEASE.json").write_text(json.dumps(manifest), encoding="utf-8")
        result = support.run_tool("verify", self.dist)
        self.assertEqual(result.returncode, 1)
        self.assertIn("signature state changed", result.stdout)

    def test_classify_artifact_table(self):
        cases = {
            "Formularly-0.3.0.6-win-x64.exe": ("windows-executable", "windows", "x64"),
            "Formularly-0.3.0.6-windows-arm64.exe": ("windows-executable", "windows", "arm64"),
            "Formularly-0.3.0.6-linux-x64.AppImage": ("linux-appimage", "linux", "x64"),
            "Formularly-0.3.0.6-linux-aarch64.deb": ("linux-deb", "linux", "arm64"),
            "Formularly-0.3.0.6-mac-arm64.dmg": ("macos-disk-image", "macos", "arm64"),
            "Formularly-0.3.0.6-mac-x64.pkg": ("macos-installer", "macos", "x64"),
            "Formularly-0.3.0.6-mac-universal.zip": ("zip-archive", "macos", "universal"),
            "formularly-0.3.0.6-py3-none-any.whl": ("python-wheel", None, None),
            "formularly-0.3.0.6.tar.gz": ("source-archive", None, None),
            "formularly-libreoffice.oxt": ("libreoffice-extension", None, None),
            "notes.txt": ("other", None, None),
        }
        for name, expected in cases.items():
            self.assertEqual(fr.classify_artifact(name), expected, name)

    def test_default_version(self):
        self.assertEqual(fr.DEFAULT_PRODUCT_VERSION, "0.4.1.0")
        self.assertEqual(fr.PRODUCT, "Formularly")


class PeInspectionTests(TemporaryDirectoryTestCase):
    def test_unsigned_pe32_and_pe32plus(self):
        pe64 = support.make_pe(self.root / "pe64.exe")
        pe32 = support.make_pe(self.root / "pe32.exe", pe32=True)
        info64 = fr.inspect_pe(pe64.read_bytes())
        self.assertEqual(info64["format"], "pe")
        self.assertEqual(info64["arch"], "x64")
        self.assertFalse(info64["signed"])
        self.assertFalse(info64["authenticode"]["present"])
        info32 = fr.inspect_pe(pe32.read_bytes())
        self.assertEqual(info32["arch"], "x86")
        self.assertFalse(info32["signed"])

    def test_invalid_pe_raises(self):
        with self.assertRaises(ValueError):
            fr.inspect_pe(b"not a pe image")
        with self.assertRaises(ValueError):
            fr.inspect_pe(b"MZ" + b"\0" * 100)
        with self.assertRaises(ValueError):
            fr.inspect_pe(b"MZ" + b"\0" * 58 + b"\x40\0\0\0" + b"XX" * 8)

    def test_pe_32_arch_detection(self):
        support.make_pe(self.root / "pe-arm64.exe", machine=0xAA64)
        info = fr.inspect_file(self.root / "pe-arm64.exe")
        self.assertEqual(info["arch"], "arm64")
        self.assertEqual(info["size"], (self.root / "pe-arm64.exe").stat().st_size)

    def test_explicit_missing_osslsigncode_fails_verification(self):
        support.make_pe(self.dist / "app.exe")
        support.run_tool("checksums", self.dist)
        report = support.run_tool(
            "verify", self.dist, "--osslsigncode", self.root / "missing-osslsigncode"
        )
        self.assertEqual(report.returncode, 1)
        self.assertIn("osslsigncode not found", report.stdout)


@unittest.skipUnless(
    support.tool_path("osslsigncode") and support.tool_path("openssl") and os.name != "nt",
    "osslsigncode and openssl are required for Authenticode signing tests",
)
class SignedPeTests(TemporaryDirectoryTestCase):
    @classmethod
    def setUpClass(cls):
        cls._pki_tmp = tempfile.TemporaryDirectory()
        cls.pki = support.make_test_pki(Path(cls._pki_tmp.name))
        if cls.pki is None:
            cls._pki_tmp.cleanup()
            raise unittest.SkipTest("could not generate a test certificate")
        cls.osslsigncode = support.tool_path("osslsigncode")

    @classmethod
    def tearDownClass(cls):
        cls._pki_tmp.cleanup()

    def sign(self, unsigned: Path, signed: Path) -> None:
        proc = support.sign_pe_with_osslsigncode(self.osslsigncode, self.pki, unsigned, signed)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_signed_pe_is_parsed_with_certificate_and_digest(self):
        unsigned = support.make_pe(self.root / "unsigned.exe")
        signed = self.root / "signed.exe"
        self.sign(unsigned, signed)
        info = fr.inspect_pe(signed.read_bytes())
        self.assertTrue(info["signed"])
        auth = info["authenticode"]
        self.assertTrue(auth["present"])
        self.assertEqual(auth["revision"], "2.0")
        self.assertEqual(auth["digest_algorithm"], "sha256")
        self.assertTrue(auth["digest_ok"])
        signature = auth["signatures"][0]
        self.assertTrue(signature["valid"])
        self.assertGreaterEqual(signature["signer_count"], 1)
        subjects = [cert["subject"] for cert in auth["certificates"]]
        self.assertTrue(any("CN=Formularly Test Code Signing" in subject for subject in subjects), subjects)
        self.assertTrue(any("CN=Formularly Test Root CA" in subject for subject in subjects), subjects)
        for cert in auth["certificates"]:
            self.assertRegex(cert["sha256"], r"^[0-9a-f]{64}$")
            self.assertRegex(cert["not_before"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

        inspect = support.run_tool("inspect", signed, "--require-signed")
        self.assertEqual(inspect.returncode, 0, inspect.stdout)
        self.assertIn("signed", inspect.stdout)
        data = json.loads(support.run_tool("inspect", signed, "--json").stdout)
        self.assertTrue(data["signed"])

    def test_tampered_pe_digest_is_detected(self):
        unsigned = support.make_pe(self.root / "unsigned.exe")
        signed = self.root / "signed.exe"
        self.sign(unsigned, signed)
        data = bytearray(signed.read_bytes())
        data[0x210] ^= 0xFF
        tampered = self.root / "tampered.exe"
        tampered.write_bytes(bytes(data))
        info = fr.inspect_pe(bytes(data))
        self.assertFalse(info["signed"])
        signature = info["authenticode"]["signatures"][0]
        self.assertFalse(signature["digest_ok"])
        self.assertFalse(signature["valid"])
        result = support.run_tool("inspect", tampered, "--require-signed")
        self.assertEqual(result.returncode, 1)

    def test_truncated_and_corrupt_certificate_tables(self):
        unsigned = support.make_pe(self.root / "unsigned.exe")
        signed = self.root / "signed.exe"
        self.sign(unsigned, signed)
        raw = signed.read_bytes()
        truncated = self.root / "truncated.exe"
        truncated.write_bytes(raw[:-64])
        info = fr.inspect_file(truncated)
        self.assertFalse(info["signed"])

        corrupt = bytearray(raw)
        cert_offset = struct.unpack_from("<I", corrupt, 0x80 + 4 + 20 + 112 + 32)[0]
        struct.pack_into("<I", corrupt, cert_offset, 0)
        corrupt_path = self.root / "corrupt.exe"
        corrupt_path.write_bytes(bytes(corrupt))
        info = fr.inspect_file(corrupt_path)
        self.assertFalse(info["signed"])
        self.assertTrue(info["authenticode"]["present"])

    def test_inspect_json_for_other_formats(self):
        other = support.write_bytes(self.root / "sample.zip", b"PK\x03\x04data")
        info = fr.inspect_file(other)
        self.assertEqual(info["format"], "zip")
        self.assertEqual(info["size"], other.stat().st_size)
        result = support.run_tool("inspect", other)
        self.assertEqual(result.returncode, 0)
        self.assertIn("zip format", result.stdout)

    def test_verify_release_with_osslsigncode_trust(self):
        unsigned = support.make_pe(self.dist / "Formularly-0.3.0.6-win-x64.exe")
        signed = self.dist / "Formularly-0.3.0.6-win-x64.exe"
        self.sign(unsigned, self.root / "signed-temp.exe")
        signed.write_bytes((self.root / "signed-temp.exe").read_bytes())
        support.write_bytes(self.dist / "formularly-0.3.0.6-source.tar.gz", b"\x1f\x8bdata")
        support.run_tool("checksums", self.dist)
        support.run_tool("manifest", self.dist)
        report = self.root / "report.json"
        result = support.run_tool(
            "verify",
            self.dist,
            "--require-manifest",
            "--osslsigncode",
            self.osslsigncode,
            "--ca-file",
            self.pki["root_pem"],
            "--json",
            report,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        data = json.loads(report.read_text(encoding="utf-8"))
        self.assertTrue(data["ok"])
        self.assertTrue(any(c["name"].startswith("authenticode:") and c["status"] == "ok" for c in data["checks"]))
        pe_entry = [entry for entry in data["files"] if entry["name"].endswith(".exe")][0]
        self.assertTrue(pe_entry["signed"])
        self.assertEqual(pe_entry["covered_by"], "embedded")

        # Without the test root CA osslsigncode cannot build a trusted chain.
        untrusted = support.run_tool(
            "verify",
            self.dist,
            "--osslsigncode",
            self.osslsigncode,
        )
        self.assertEqual(untrusted.returncode, 1)
        self.assertIn("authenticode", untrusted.stdout)


class MachoInspectionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_thin_macho_signed_and_unsigned(self):
        signed = support.make_macho(self.root / "signed", cputype=0x0100000C, signed=True)
        info = fr.inspect_macho(signed.read_bytes())
        self.assertTrue(info["signed"])
        self.assertEqual(info["arch"], "arm64")
        self.assertTrue(info["code_signature"]["magic_ok"])
        self.assertEqual(info["code_signature"]["size"], 16)

        unsigned = support.make_macho(self.root / "unsigned", cputype=0x01000007, signed=False)
        info = fr.inspect_macho(unsigned.read_bytes())
        self.assertFalse(info["signed"])
        self.assertEqual(info["arch"], "x64")
        self.assertIsNone(info["code_signature"])

    def test_universal_macho(self):
        universal = support.make_universal_macho(
            self.root / "universal", [(0x0100000C, True), (0x01000007, True)]
        )
        info = fr.inspect_macho(universal.read_bytes())
        self.assertTrue(info["signed"])
        self.assertEqual(info["arch"], "universal")
        self.assertEqual(info["architectures"], ["arm64", "x64"])
        self.assertEqual(len(info["slices"]), 2)

        partial = support.make_universal_macho(
            self.root / "partial", [(0x0100000C, True), (0x01000007, False)]
        )
        info = fr.inspect_macho(partial.read_bytes())
        self.assertFalse(info["signed"])
        self.assertEqual(info["architectures"], ["arm64", "x64"])

    def test_macho_bad_magic_and_truncated(self):
        with self.assertRaises(ValueError):
            fr.inspect_macho(b"\xcf\xfa\xed\xfe" + b"\0" * 4)
        bad = bytearray(support.make_macho(self.root / "bad", signed=True).read_bytes())
        bad[-16:-12] = b"\0\0\0\0"
        info = fr.inspect_macho(bytes(bad))
        self.assertFalse(info["signed"])
        self.assertFalse(info["code_signature"]["magic_ok"])

    def test_inspect_file_reports_macho(self):
        path = support.make_macho(self.root / "Formularly", signed=True)
        info = fr.inspect_file(path)
        self.assertEqual(info["format"], "macho")
        self.assertTrue(info["signed"])
        result = support.run_tool("inspect", path, "--require-signed")
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_inspect_app_bundle_executable(self):
        app = self.root / "Formularly.app"
        executable = app / "Contents" / "MacOS" / "Formularly"
        support.make_macho(executable, signed=True)
        result = support.run_tool("inspect", app, "--require-signed")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Formularly.app/Contents/MacOS/Formularly", result.stdout)
        self.assertIn("signed", result.stdout)
        support.make_macho(executable, signed=False)
        unsigned = support.run_tool("inspect", app, "--require-signed")
        self.assertEqual(unsigned.returncode, 1)
        empty = self.root / "Empty.app"
        empty.mkdir()
        missing = support.run_tool("inspect", empty)
        self.assertEqual(missing.returncode, 2)


class FormatDetectionTests(unittest.TestCase):
    def test_detect_format_sniffing(self):
        cases = [
            (b"PK\x03\x04rest", b"", 10, "zip"),
            (b"\x1f\x8brest", b"", 10, "gzip"),
            (b"\xfd7zXZ\x00rest", b"", 10, "xz"),
            (b"\x28\xb5\x2f\xfdrest", b"", 10, "zstd"),
            (b"BZhrest", b"", 10, "bzip2"),
            (b"!<arch>\nrest", b"", 10, "ar"),
            (b"xar!rest", b"", 10, "xar"),
            (b"\x7fELFrest", b"", 10, "elf"),
            (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", b"", 10, "ole"),
            (b"MZrest", b"", 10, "pe"),
            (b"data", b"koly" + b"\0" * 508, 1024, "dmg"),
            (b"a" * 257 + b"ustar", b"", 600, "tar"),
            (b"\xca\xfe\xba\xbe" + struct.pack(">I", 90), b"", 8, "other"),
        ]
        for head, tail, size, expected in cases:
            self.assertEqual(fr.detect_format(head, tail, size), expected, head[:8])

    def test_inspect_file_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dmg = support.make_fake_dmg(root / "Formularly.dmg")
            self.assertEqual(fr.inspect_file(dmg)["format"], "dmg")
            deb = support.write_bytes(root / "pkg.deb", b"!<arch>\ndebian-binary")
            self.assertEqual(fr.inspect_file(deb)["format"], "ar")


@unittest.skipUnless(
    support.tool_path("gpg") and support.tool_path("bash") and os.name != "nt",
    "gpg and bash are required for OpenPGP tests",
)
class GpgSignatureTests(TemporaryDirectoryTestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.mkdtemp(prefix="frm-gpg-")
        os.chmod(cls.home, 0o700)
        env = dict(os.environ)
        env["GNUPGHOME"] = cls.home
        proc = support.run_command(
            [
                "gpg",
                "--batch",
                "--passphrase",
                "",
                "--quick-gen-key",
                "Formularly Test <test@example.invalid>",
                "ed25519",
                "sign",
                "0",
            ],
            env=env,
            timeout=120,
        )
        if proc.returncode != 0:
            shutil.rmtree(cls.home, ignore_errors=True)
            raise unittest.SkipTest("gpg could not create a test key: " + proc.stderr[-200:])
        listing = support.run_command(
            ["gpg", "--batch", "--with-colons", "--list-secret-keys"], env=env
        )
        fpr = None
        for line in listing.stdout.splitlines():
            if line.startswith("fpr:"):
                fpr = line.split(":")[9]
                break
        if not fpr:
            shutil.rmtree(cls.home, ignore_errors=True)
            raise unittest.SkipTest("gpg did not report a fingerprint")
        cls.fingerprint = fpr

    @classmethod
    def tearDownClass(cls):
        support.run_command(["gpgconf", "--kill", "gpg-agent"], env={"GNUPGHOME": cls.home})
        shutil.rmtree(cls.home, ignore_errors=True)

    def gpg_env(self):
        env = os.environ.copy()
        env["GNUPGHOME"] = self.home
        return env

    def make_signed_dist(self):
        support.write_bytes(self.dist / "formularly-0.3.0.6-source.tar.gz", b"\x1f\x8bdata")
        support.write_bytes(self.dist / "formularly-0.3.0.6-py3-none-any.whl", b"PK\x03\x04whl")
        support.run_tool("checksums", self.dist)
        result = support.run_script(
            "sign_checksums.sh",
            "--gpg-key",
            self.fingerprint,
            self.dist,
            env=self.gpg_env(),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_signed_checksums_cover_release_files(self):
        self.make_signed_dist()
        self.assertTrue((self.dist / "SHA256SUMS.asc").is_file())
        self.assertTrue((self.dist / "SHA512SUMS.asc").is_file())
        report_path = self.root / "report.json"
        result = support.run_tool(
            "verify",
            self.dist,
            "--require-signed",
            "--gpg-homedir",
            self.home,
            "--json",
            report_path,
            env=self.gpg_env(),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        self.assertTrue(
            any(
                check["name"] == "signature:SHA256SUMS:SHA256SUMS.asc" and check["status"] == "ok"
                for check in report["checks"]
            )
        )
        self.assertTrue(
            any("fingerprint=" + self.fingerprint in check["detail"] for check in report["checks"])
        )
        for entry in report["files"]:
            self.assertEqual(entry["covered_by"], "signed-checksums")

    def test_unsigned_release_fails_require_signed(self):
        support.write_bytes(self.dist / "formularly-0.3.0.6-source.tar.gz", b"\x1f\x8bdata")
        support.run_tool("checksums", self.dist)
        result = support.run_tool("verify", self.dist, "--require-signed", env=self.gpg_env())
        self.assertEqual(result.returncode, 1)
        self.assertIn("unsigned release files", result.stdout)
        result = support.run_tool("verify", self.dist, env=self.gpg_env())
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("warning", result.stdout.lower())

    def test_corrupt_signature_fails(self):
        self.make_signed_dist()
        (self.dist / "SHA256SUMS.asc").write_text("not a signature\n", encoding="utf-8")
        result = support.run_tool(
            "verify", self.dist, "--gpg-homedir", self.home, env=self.gpg_env()
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAILED", result.stdout)

    def test_per_file_detached_signature(self):
        artifact = support.write_bytes(self.dist / "Formularly-0.3.0.6-linux-x64.AppImage", b"\x7fELFdata")
        support.run_tool("checksums", self.dist)
        sig = self.dist / (artifact.name + ".asc")
        proc = support.run_command(
            ["gpg", "--batch", "--yes", "--armor", "--detach-sign", "--output", str(sig), str(artifact)],
            env=self.gpg_env(),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = support.run_tool(
            "verify", self.dist, "--require-signed", "--gpg-homedir", self.home, env=self.gpg_env()
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_sign_checksums_verify_mode(self):
        self.make_signed_dist()
        ok = support.run_script(
            "sign_checksums.sh", "--verify", self.dist, env=self.gpg_env()
        )
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertIn("[verified]", ok.stdout)
        sums = self.dist / "SHA256SUMS"
        sums.write_bytes(sums.read_bytes() + b"\n")
        bad = support.run_script("sign_checksums.sh", "--verify", self.dist, env=self.gpg_env())
        self.assertEqual(bad.returncode, 1)

    def test_verify_gpg_signature_function(self):
        target = support.write_bytes(self.root / "target.bin", b"payload")
        sig = self.root / "target.bin.asc"
        proc = support.run_command(
            ["gpg", "--batch", "--yes", "--armor", "--detach-sign", "--output", str(sig), str(target)],
            env=self.gpg_env(),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = fr.verify_gpg_signature(target, sig, support.tool_path("gpg"), self.home)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["fingerprint"], self.fingerprint)
        target.write_bytes(b"changed")
        result = fr.verify_gpg_signature(target, sig, support.tool_path("gpg"), self.home)
        self.assertFalse(result["ok"])

    def test_signed_manifest_is_verified(self):
        self.make_signed_dist()
        support.run_tool("manifest", self.dist)
        manifest_sig = self.dist / "RELEASE.json.asc"
        proc = support.run_command(
            ["gpg", "--batch", "--yes", "--armor", "--detach-sign", "--output", str(manifest_sig), str(self.dist / "RELEASE.json")],
            env=self.gpg_env(),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = support.run_tool(
            "verify",
            self.dist,
            "--require-signed",
            "--require-manifest",
            "--gpg-homedir",
            self.home,
            env=self.gpg_env(),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("signature:RELEASE.json:RELEASE.json.asc", result.stdout)
        manifest_sig.write_text("broken\n", encoding="utf-8")
        bad = support.run_tool(
            "verify",
            self.dist,
            "--require-signed",
            "--gpg-homedir",
            self.home,
            env=self.gpg_env(),
        )
        self.assertEqual(bad.returncode, 1)


@unittest.skipUnless(
    support.tool_path("minisign") and support.tool_path("bash") and os.name != "nt",
    "minisign and bash are required for minisign tests",
)
class MinisignTests(TemporaryDirectoryTestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = tempfile.mkdtemp(prefix="frm-mini-")
        cls.pub = str(Path(cls.keys) / "formularly.pub")
        cls.sec = str(Path(cls.keys) / "formularly.key")
        proc = support.run_command(["minisign", "-G", "-p", cls.pub, "-s", cls.sec, "-W"])
        if proc.returncode != 0:
            shutil.rmtree(cls.keys, ignore_errors=True)
            raise unittest.SkipTest("minisign could not create a key pair")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.keys, ignore_errors=True)

    def test_minisign_roundtrip_and_tamper(self):
        support.write_bytes(self.dist / "formularly-0.3.0.6-source.tar.gz", b"\x1f\x8bdata")
        support.run_tool("checksums", self.dist, "--algorithm", "sha256")
        sign = support.run_script(
            "sign_checksums.sh",
            "--no-gpg",
            "--minisign",
            support.tool_path("minisign"),
            "--minisign-key",
            self.sec,
            self.dist,
        )
        self.assertEqual(sign.returncode, 0, sign.stdout + sign.stderr)
        self.assertTrue((self.dist / "SHA256SUMS.minisig").is_file())

        verify = support.run_tool(
            "verify",
            self.dist,
            "--require-signed",
            "--minisign",
            support.tool_path("minisign"),
            "--minisign-pubkey",
            self.pub,
        )
        self.assertEqual(verify.returncode, 0, verify.stdout + verify.stderr)

        (self.dist / "formularly-0.3.0.6-source.tar.gz").write_bytes(b"changed")
        bad = support.run_tool(
            "verify",
            self.dist,
            "--minisign",
            support.tool_path("minisign"),
            "--minisign-pubkey",
            self.pub,
        )
        self.assertEqual(bad.returncode, 1)

    def test_minisign_requires_public_key(self):
        support.write_bytes(self.dist / "a.bin", b"alpha")
        support.run_tool("checksums", self.dist, "--algorithm", "sha256")
        support.run_script(
            "sign_checksums.sh",
            "--no-gpg",
            "--minisign",
            support.tool_path("minisign"),
            "--minisign-key",
            self.sec,
            self.dist,
        )
        result = support.run_tool(
            "verify", self.dist, "--minisign", support.tool_path("minisign")
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("public-key-missing", result.stdout)


@unittest.skipUnless(
    support.tool_path("gpg")
    and support.tool_path("osslsigncode")
    and support.tool_path("openssl")
    and support.tool_path("bash")
    and os.name != "nt",
    "gpg, osslsigncode, openssl and bash are required for the end-to-end test",
)
class EndToEndReleaseTests(TemporaryDirectoryTestCase):
    def test_complete_signed_release(self):
        pki = support.make_test_pki(self.root / "pki-work")
        self.assertIsNotNone(pki)
        gpg_home = tempfile.mkdtemp(prefix="frm-gpg-")
        self.addCleanup(shutil.rmtree, gpg_home, ignore_errors=True)
        env = os.environ.copy()
        env["GNUPGHOME"] = gpg_home
        proc = support.run_command(
            [
                "gpg",
                "--batch",
                "--passphrase",
                "",
                "--quick-gen-key",
                "Release Test <release@example.invalid>",
                "ed25519",
                "sign",
                "0",
            ],
            env=env,
        )
        if proc.returncode != 0:
            self.skipTest("gpg key generation failed")
        listing = support.run_command(
            ["gpg", "--batch", "--with-colons", "--list-secret-keys"], env=env
        )
        fpr = next(line.split(":")[9] for line in listing.stdout.splitlines() if line.startswith("fpr:"))

        unsigned = support.make_pe(self.root / "unsigned.exe")
        signed = self.dist / "Formularly-0.3.0.6-win-x64.exe"
        sign = support.sign_pe_with_osslsigncode(support.tool_path("osslsigncode"), pki, unsigned, signed)
        self.assertEqual(sign.returncode, 0, sign.stdout + sign.stderr)
        support.write_bytes(self.dist / "Formularly-0.3.0.6-linux-x64.AppImage", b"\x7fELFdata")
        support.write_bytes(self.dist / "formularly-0.3.0.6-source.tar.gz", b"\x1f\x8bdata")
        support.write_bytes(self.dist / "formularly-0.3.0.6-py3-none-any.whl", b"PK\x03\x04whl")
        self.assertEqual(support.run_tool("checksums", self.dist).returncode, 0)
        sign_sums = support.run_script(
            "sign_checksums.sh", "--gpg-key", fpr, self.dist, env=env
        )
        self.assertEqual(sign_sums.returncode, 0, sign_sums.stdout + sign_sums.stderr)
        manifest = support.run_tool("manifest", self.dist, "--commit", "abc123")
        self.assertEqual(manifest.returncode, 0, manifest.stderr)

        report_path = self.root / "final-report.json"
        verify = support.run_tool(
            "verify",
            self.dist,
            "--require-signed",
            "--require-manifest",
            "--osslsigncode",
            support.tool_path("osslsigncode"),
            "--ca-file",
            pki["root_pem"],
            "--gpg-homedir",
            gpg_home,
            "--json",
            report_path,
            env=env,
        )
        self.assertEqual(verify.returncode, 0, verify.stdout + verify.stderr)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        covered = {entry["name"]: entry["covered_by"] for entry in report["files"]}
        self.assertEqual(covered["Formularly-0.3.0.6-win-x64.exe"], "embedded")
        self.assertEqual(covered["formularly-0.3.0.6-source.tar.gz"], "signed-checksums")
        self.assertTrue(all(c["status"] in ("ok", "warning") for c in report["checks"]))

        # Any change after signing is caught.
        payload = self.dist / "formularly-0.3.0.6-source.tar.gz"
        payload.write_bytes(payload.read_bytes() + b"tamper")
        failed = support.run_tool(
            "verify",
            self.dist,
            "--require-signed",
            "--require-manifest",
            "--osslsigncode",
            support.tool_path("osslsigncode"),
            "--ca-file",
            pki["root_pem"],
            "--gpg-homedir",
            gpg_home,
            env=env,
        )
        self.assertEqual(failed.returncode, 1)


if __name__ == "__main__":
    unittest.main()
