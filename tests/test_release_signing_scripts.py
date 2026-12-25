"""Tests for the signing shell scripts and PowerShell wrappers."""
from __future__ import annotations

import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_signing_support as support
from release_signing_support import fr

BASH = support.tool_path("bash")
OPENSSL = support.tool_path("openssl")
OSSIGN = support.tool_path("osslsigncode")
GPG = support.tool_path("gpg")
MINISIGN = support.tool_path("minisign")
SHELLCHECK = support.tool_path("shellcheck")
PWSH = support.tool_path("pwsh")

POSIX = os.name != "nt"


def make_app(root: Path) -> Path:
    app = root / "Formularly.app"
    support.write_bytes(app / "Contents" / "MacOS" / "Formularly", b"main-binary")
    support.write_bytes(
        app / "Contents" / "Frameworks" / "libffmpeg.dylib", b"dylib"
    )
    support.write_bytes(
        app
        / "Contents"
        / "Frameworks"
        / "Electron Framework.framework"
        / "Versions"
        / "A"
        / "Electron Framework",
        b"framework-binary",
    )
    support.write_bytes(
        app
        / "Contents"
        / "Frameworks"
        / "Formularly Helper.app"
        / "Contents"
        / "MacOS"
        / "Formularly Helper",
        b"helper-binary",
    )
    return app


def install_macos_mocks(bin_dir: Path, log: Path) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    common = (
        "#!/usr/bin/env bash\n"
        f"LOG='{log}'\n"
        "name=\"$(basename \"$0\")\"\n"
        "{\n"
        "  printf '%s' \"$name\"\n"
        "  for arg in \"$@\"; do printf ' %s' \"$arg\"; done\n"
        "  printf '\\n'\n"
        "} >> \"$LOG\"\n"
    )
    support.write_executable(bin_dir / "codesign", common + "exit 0\n")
    support.write_executable(bin_dir / "spctl", common + "exit 0\n")
    support.write_executable(bin_dir / "pkgutil", common + "exit 0\n")
    support.write_executable(
        bin_dir / "hdiutil",
        common + "for arg in \"$@\"; do last=\"$arg\"; done\nprintf 'dmg' > \"$last\"\nexit 0\n",
    )
    support.write_executable(
        bin_dir / "ditto",
        common + "for arg in \"$@\"; do last=\"$arg\"; done\nprintf 'zip' > \"$last\"\nexit 0\n",
    )
    support.write_executable(
        bin_dir / "productsign",
        common
        + "prev=''\ncur=''\nfor arg in \"$@\"; do prev=\"$cur\"; cur=\"$arg\"; done\n"
        + "cp \"$prev\" \"$cur\"\nexit 0\n",
    )
    support.write_executable(bin_dir / "xcrun", common + "exit 0\n")


def log_lines(log: Path) -> list[str]:
    if not log.is_file():
        return []
    return [line for line in log.read_text(encoding="utf-8").splitlines() if line]


def create_gpg_home() -> tuple[str, str] | None:
    if not GPG:
        return None
    home = tempfile.mkdtemp(prefix="frm-gpg-")
    os.chmod(home, 0o700)
    env = os.environ.copy()
    env["GNUPGHOME"] = home
    proc = support.run_command(
        [
            GPG,
            "--batch",
            "--passphrase",
            "",
            "--quick-gen-key",
            "Script Test <script@example.invalid>",
            "ed25519",
            "sign",
            "0",
        ],
        env=env,
    )
    if proc.returncode != 0:
        shutil.rmtree(home, ignore_errors=True)
        return None
    listing = support.run_command(
        [GPG, "--batch", "--with-colons", "--list-secret-keys"], env=env
    )
    for line in listing.stdout.splitlines():
        if line.startswith("fpr:"):
            return home, line.split(":")[9]
    shutil.rmtree(home, ignore_errors=True)
    return None


@unittest.skipUnless(BASH and POSIX, "bash is required for shell script tests")
class ShellSyntaxTests(unittest.TestCase):
    def test_bash_syntax(self):
        for script in sorted(support.SCRIPTS.glob("*.sh")):
            result = support.run_command([BASH, "-n", script])
            self.assertEqual(result.returncode, 0, f"{script.name}: {result.stderr}")

    @unittest.skipUnless(SHELLCHECK, "shellcheck is not installed")
    def test_shellcheck_clean(self):
        scripts = sorted(str(path) for path in support.SCRIPTS.glob("*.sh"))
        result = support.run_command(
            [SHELLCHECK, "--shell=bash", "--severity=style", *scripts]
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


@unittest.skipUnless(BASH and OPENSSL and POSIX, "bash and openssl are required")
class MakeTestCertTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.out = self.root / "certs"

    def test_creates_verifiable_chain_and_restricts_key_permissions(self):
        env = os.environ.copy()
        env["OPENSSL"] = OPENSSL
        result = support.run_command(
            [
                BASH,
                support.SCRIPTS / "make_test_cert.sh",
                self.out,
                "--name",
                "Formularly Test",
                "--password",
                "secretpw",
                "--days",
                "30",
            ],
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("formularly-test-codesign.pfx", result.stdout)
        for name in (
            "formularly-test-root.pem",
            "formularly-test-root.key",
            "formularly-test-codesign.pem",
            "formularly-test-codesign.key",
            "formularly-test-codesign.pfx",
            "formularly-test-codesign.cer",
            "README.txt",
        ):
            self.assertTrue((self.out / name).is_file(), name)
        self.assertEqual(stat.S_IMODE((self.out / "formularly-test-codesign.key").stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.out / "formularly-test-codesign.pfx").stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.out / "formularly-test-codesign.pem").stat().st_mode), 0o644)

        verify = support.run_command(
            [OPENSSL, "verify", "-CAfile", self.out / "formularly-test-root.pem", self.out / "formularly-test-codesign.pem"]
        )
        self.assertEqual(verify.returncode, 0, verify.stderr + verify.stdout)
        eku = support.run_command(
            [OPENSSL, "x509", "-in", self.out / "formularly-test-codesign.pem", "-noout", "-ext", "extendedKeyUsage"]
        )
        self.assertEqual(eku.returncode, 0, eku.stderr)
        lowered = eku.stdout.lower()
        self.assertTrue("code signing" in lowered or "codesigning" in lowered, eku.stdout)
        pfx_base = [
            OPENSSL,
            "pkcs12",
            "-in",
            self.out / "formularly-test-codesign.pfx",
            "-passin",
            "pass:secretpw",
            "-nokeys",
        ]
        pfx = support.run_command(pfx_base)
        read_args = list(pfx_base)
        if pfx.returncode != 0:
            read_args.insert(2, "-legacy")
            pfx = support.run_command(read_args)
        self.assertEqual(pfx.returncode, 0, pfx.stderr)
        self.assertGreaterEqual(pfx.stdout.count("BEGIN CERTIFICATE"), 2)
        bad_args = list(read_args)
        bad_args[bad_args.index("pass:secretpw")] = "pass:wrong"
        bad = support.run_command(bad_args)
        self.assertNotEqual(bad.returncode, 0)

    def test_refuses_overwrite_without_force(self):
        env = os.environ.copy()
        env["OPENSSL"] = OPENSSL
        first = support.run_command(
            [BASH, support.SCRIPTS / "make_test_cert.sh", self.out], env=env
        )
        self.assertEqual(first.returncode, 0, first.stderr)
        second = support.run_command(
            [BASH, support.SCRIPTS / "make_test_cert.sh", self.out], env=env
        )
        self.assertEqual(second.returncode, 1)
        self.assertIn("--force", second.stderr)
        forced = support.run_command(
            [BASH, support.SCRIPTS / "make_test_cert.sh", self.out, "--force"], env=env
        )
        self.assertEqual(forced.returncode, 0, forced.stderr)

    def test_invalid_days(self):
        env = os.environ.copy()
        env["OPENSSL"] = OPENSSL
        result = support.run_command(
            [BASH, support.SCRIPTS / "make_test_cert.sh", self.out, "--days", "zero"], env=env
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("--days", result.stderr)


@unittest.skipUnless(BASH and OPENSSL and OSSIGN and POSIX, "osslsigncode and openssl are required")
class SignWindowsShTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._pki_tmp = tempfile.TemporaryDirectory()
        cls.pki = support.make_test_pki(Path(cls._pki_tmp.name))
        if cls.pki is None:
            cls._pki_tmp.cleanup()
            raise unittest.SkipTest("could not create test certificates")

    @classmethod
    def tearDownClass(cls):
        cls._pki_tmp.cleanup()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.target = support.make_pe(self.root / "Formularly-0.3.0.6-win-x64.exe")
        self.env = os.environ.copy()
        self.env["FORMULARLY_OSSLSIGNCODE"] = OSSIGN

    def run_sign(self, *args, env=None):
        merged = self.env.copy()
        if env:
            merged.update(env)
        return support.run_command(
            [BASH, support.SCRIPTS / "sign_windows.sh", *args], env=merged
        )

    def test_sign_with_pfx_and_verify(self):
        result = self.run_sign(
            "--pfx",
            self.pki["pfx"],
            "--password",
            self.pki["password"],
            "--no-timestamp",
            "--ca-file",
            self.pki["root_pem"],
            self.target,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("[signed]", result.stdout)
        self.assertIn("[verified]", result.stdout)
        info = fr.inspect_file(self.target)
        self.assertTrue(info["signed"])
        subjects = [cert["subject"] for cert in info["authenticode"]["certificates"]]
        self.assertTrue(any("Formularly Test Code Signing" in subject for subject in subjects))

    def test_sign_with_pem_and_password_env_and_no_verify(self):
        result = self.run_sign(
            "--cert",
            self.pki["leaf_pem"],
            "--key",
            self.pki["leaf_key"],
            "--no-timestamp",
            "--no-verify",
            self.target,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("[signed]", result.stdout)
        self.assertNotIn("[verified]", result.stdout)
        self.assertTrue(fr.inspect_file(self.target)["signed"])

        missing_env = self.run_sign(
            "--pfx",
            self.pki["pfx"],
            "--password-env",
            "TEST_SIGN_PASSWORD_UNSET",
            "--no-timestamp",
            self.target,
        )
        self.assertEqual(missing_env.returncode, 1)
        self.assertIn("TEST_SIGN_PASSWORD_UNSET", missing_env.stderr)

    def test_wrong_password_leaves_original_untouched(self):
        original = self.target.read_bytes()
        result = self.run_sign(
            "--pfx",
            self.pki["pfx"],
            "--password",
            "wrong-password",
            "--no-timestamp",
            self.target,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("signing failed", result.stderr)
        self.assertEqual(self.target.read_bytes(), original)
        leftovers = [p.name for p in self.root.iterdir() if p.name != self.target.name]
        self.assertEqual(leftovers, [])

    def test_verify_only(self):
        unsigned = self.run_sign("--verify-only", self.target)
        self.assertEqual(unsigned.returncode, 1)
        signed = self.run_sign(
            "--pfx",
            self.pki["pfx"],
            "--password",
            self.pki["password"],
            "--no-timestamp",
            "--ca-file",
            self.pki["root_pem"],
            self.target,
        )
        self.assertEqual(signed.returncode, 0, signed.stderr)
        verify = self.run_sign(
            "--verify-only", "--ca-file", self.pki["root_pem"], self.target
        )
        self.assertEqual(verify.returncode, 0, verify.stdout + verify.stderr)

    def test_error_paths(self):
        missing_tool = self.run_sign(
            "--osslsigncode", "/nonexistent/osslsigncode", "--pfx", self.pki["pfx"], "--password", "x", self.target
        )
        self.assertEqual(missing_tool.returncode, 1)
        self.assertIn("osslsigncode", missing_tool.stderr)

        missing_file = self.run_sign("--pfx", self.pki["pfx"], "--password", "x", self.root / "missing.exe")
        self.assertEqual(missing_file.returncode, 1)
        self.assertIn("file not found", missing_file.stderr)

        no_credentials = self.run_sign(self.target)
        self.assertEqual(no_credentials.returncode, 2)
        self.assertIn("--pfx", no_credentials.stderr)

        help_result = self.run_sign("--help")
        self.assertEqual(help_result.returncode, 0)
        self.assertIn("Usage", help_result.stdout)

    def test_timestamp_argument_is_included(self):
        # Use a deliberately unreachable timestamp server: osslsigncode must report failure
        # and the original file must remain unchanged.
        original = self.target.read_bytes()
        result = self.run_sign(
            "--pfx",
            self.pki["pfx"],
            "--password",
            self.pki["password"],
            "--timestamp",
            "http://127.0.0.1:9/timestamp",
            self.target,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.target.read_bytes(), original)


@unittest.skipUnless(BASH and POSIX, "bash is required for macOS script tests")
class SignMacosShTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.app = make_app(self.root)
        self.bin_dir = self.root / "bin"
        self.log = self.root / "mock.log"
        install_macos_mocks(self.bin_dir, self.log)
        self.env = os.environ.copy()
        self.env["PATH"] = str(self.bin_dir) + os.pathsep + self.env.get("PATH", "")
        self.identity = "Developer ID Application: Formularly (TEAMID)"
        self.installer = "Developer ID Installer: Formularly (TEAMID)"

    def run_macos(self, *args, env=None):
        merged = self.env.copy()
        if env:
            merged.update(env)
        return support.run_command(
            [BASH, support.SCRIPTS / "sign_macos.sh", *args], env=merged
        )

    def test_dry_run_app(self):
        result = self.run_macos("--dry-run", "--identity", self.identity, "app", self.app)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(log_lines(self.log), [])
        lines = [line for line in result.stdout.splitlines() if line.startswith("+")]
        sign_lines = [line for line in lines if "codesign --force" in line]
        self.assertEqual(len(sign_lines), 4)
        self.assertIn("libffmpeg.dylib", sign_lines[0])
        self.assertIn("Electron Framework.framework", sign_lines[1])
        self.assertIn("Formularly Helper.app", sign_lines[2])
        self.assertIn(str(self.app), sign_lines[3])
        for line in sign_lines:
            self.assertIn("--options runtime", line)
            self.assertIn("--timestamp", line)
            self.assertIn(self.identity, line)
        self.assertTrue(any("codesign --verify --deep --strict" in line for line in lines))
        self.assertTrue(any("spctl -a -vvv -t exec" in line for line in lines))

    def test_app_signing_order_with_mocks(self):
        result = self.run_macos("--identity", self.identity, "app", self.app)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = log_lines(self.log)
        sign_lines = [line for line in lines if line.startswith("codesign --force")]
        self.assertEqual(len(sign_lines), 4)
        self.assertIn("libffmpeg.dylib", sign_lines[0])
        self.assertIn("Electron Framework.framework", sign_lines[1])
        self.assertIn("Formularly Helper.app", sign_lines[2])
        self.assertTrue(sign_lines[3].endswith("-- " + str(self.app)))
        verify_lines = [line for line in lines if line.startswith("codesign --verify")]
        self.assertEqual(len(verify_lines), 1)
        self.assertIn("--deep --strict --verbose=2", verify_lines[0])
        self.assertEqual(sum(1 for line in lines if line.startswith("spctl ")), 1)

    def test_entitlements_only_on_main_app(self):
        entitlements = support.write_text(
            self.root / "entitlements.plist", "<plist><dict/></plist>"
        )
        result = self.run_macos(
            "--identity", self.identity, "--entitlements", entitlements, "app", self.app
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        sign_lines = [line for line in log_lines(self.log) if line.startswith("codesign --force")]
        self.assertNotIn("--entitlements", sign_lines[0])
        self.assertNotIn("--entitlements", sign_lines[1])
        self.assertIn("--entitlements " + str(entitlements), sign_lines[3])

        missing = self.run_macos(
            "--identity", self.identity, "--entitlements", self.root / "missing.plist", "app", self.app
        )
        self.assertEqual(missing.returncode, 1)
        self.assertIn("entitlements file not found", missing.stderr)

    def test_no_timestamp_flag(self):
        result = self.run_macos("--identity", self.identity, "--no-timestamp", "app", self.app)
        self.assertEqual(result.returncode, 0, result.stderr)
        for line in log_lines(self.log):
            if line.startswith("codesign --force"):
                self.assertNotIn("--timestamp", line)

    def test_dmg_flow_with_notarization(self):
        result = self.run_macos(
            "--identity",
            self.identity,
            "--notarize",
            "--notary-profile",
            "formularly-notary",
            "dmg",
            self.app,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        dmg = self.app.parent / "Formularly.dmg"
        self.assertTrue(dmg.is_file())
        lines = log_lines(self.log)
        self.assertTrue(any(line.startswith("hdiutil create") and "-srcfolder" in line for line in lines))
        self.assertTrue(any(line.startswith("codesign --force") and str(dmg) in line for line in lines))
        self.assertTrue(any("spctl -a -vvv -t open --context context:primary-signature" in line for line in lines))
        self.assertTrue(
            any(
                line.startswith("xcrun notarytool submit")
                and str(dmg) in line
                and "--keychain-profile formularly-notary --wait" in line
                for line in lines
            )
        )
        self.assertTrue(any(line.startswith("xcrun stapler staple " + str(dmg)) for line in lines))
        self.assertTrue(any(line.startswith("xcrun stapler validate " + str(dmg)) for line in lines))

    def test_dmg_existing_file_requires_force(self):
        dmg = self.app.parent / "Formularly.dmg"
        dmg.write_bytes(b"existing")
        refused = self.run_macos("--identity", self.identity, "dmg", self.app)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("--force", refused.stderr)
        forced = self.run_macos("--identity", self.identity, "--force", "dmg", self.app)
        self.assertEqual(forced.returncode, 0, forced.stdout + forced.stderr)
        self.assertGreater(dmg.stat().st_size, 0)

    def test_dmg_signing_existing_dmg_directly(self):
        dmg = support.make_fake_dmg(self.root / "Formularly-0.3.0.6-mac-arm64.dmg")
        result = self.run_macos(
            "--identity", self.identity, "--force", "dmg", dmg
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = log_lines(self.log)
        self.assertTrue(any(line.startswith("codesign --force") and str(dmg) in line for line in lines))
        self.assertFalse(any(line.startswith("hdiutil") for line in lines))

    def test_pkg_flow(self):
        pkg = support.write_bytes(self.root / "Formularly-0.3.0.6-mac-x64.pkg", b"pkg-data")
        out = self.root / "signed.pkg"
        result = self.run_macos(
            "--installer-identity",
            self.installer,
            "--output",
            out,
            "pkg",
            pkg,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(out.is_file())
        lines = log_lines(self.log)
        self.assertTrue(
            any(
                line.startswith("productsign --sign " + self.installer)
                and str(pkg) in line
                and str(out) in line
                for line in lines
            )
        )
        self.assertTrue(any(line.startswith("pkgutil --check-signature " + str(out)) for line in lines))

        # In-place signing replaces the original package.
        in_place = self.run_macos(
            "--installer-identity", self.installer, "--no-timestamp", "pkg", pkg
        )
        self.assertEqual(in_place.returncode, 0, in_place.stdout + in_place.stderr)
        self.assertTrue(pkg.is_file())
        self.assertNotIn("--timestamp", [l for l in log_lines(self.log) if l.startswith("productsign")][-1])

    def test_notarize_app_command(self):
        result = self.run_macos(
            "--notary-profile", "profile-name", "--stapled", "notarize", self.app
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = log_lines(self.log)
        self.assertTrue(any(line.startswith("ditto -c -k --keepParent") for line in lines))
        submit = [line for line in lines if line.startswith("xcrun notarytool submit")]
        self.assertEqual(len(submit), 1)
        self.assertIn("--keychain-profile profile-name --wait", submit[0])
        self.assertTrue(submit[0].split()[3].endswith(".zip"))
        self.assertTrue(any(line.startswith("xcrun stapler staple " + str(self.app)) for line in lines))
        self.assertTrue(any(line.startswith("xcrun stapler validate " + str(self.app)) for line in lines))

    def test_verify_command_variants(self):
        app_verify = self.run_macos("--stapled", "verify", self.app)
        self.assertEqual(app_verify.returncode, 0, app_verify.stderr)
        lines = log_lines(self.log)
        self.assertTrue(any(line.startswith("codesign --verify --deep --strict") for line in lines))
        self.assertTrue(any(line.startswith("spctl -a -vvv -t exec") for line in lines))
        self.assertTrue(any(line.startswith("xcrun stapler validate") for line in lines))

        self.log.write_text("", encoding="utf-8")
        pkg = support.write_bytes(self.root / "p.pkg", b"pkg")
        pkg_verify = self.run_macos("verify", pkg)
        self.assertEqual(pkg_verify.returncode, 0, pkg_verify.stderr)
        self.assertTrue(any(line.startswith("pkgutil --check-signature") for line in log_lines(self.log)))

    def test_environment_defaults_and_errors(self):
        env = {
            "FORMULARLY_MACOS_IDENTITY": self.identity,
            "FORMULARLY_NOTARY_PROFILE": "env-profile",
        }
        result = self.run_macos("--dry-run", "app", self.app, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(self.identity, result.stdout)

        missing_identity = self.run_macos("app", self.app, env={"FORMULARLY_MACOS_IDENTITY": ""})
        self.assertEqual(missing_identity.returncode, 2)
        self.assertIn("FORMULARLY_MACOS_IDENTITY", missing_identity.stderr)

        missing_profile = self.run_macos(
            "--identity", self.identity, "notarize", self.app, env={"FORMULARLY_NOTARY_PROFILE": ""}
        )
        self.assertEqual(missing_profile.returncode, 2)
        self.assertIn("FORMULARLY_NOTARY_PROFILE", missing_profile.stderr)

        unknown = self.run_macos("--identity", self.identity, "bogus", self.app)
        self.assertEqual(unknown.returncode, 2)
        self.assertIn("unknown command", unknown.stderr)

        missing_app = self.run_macos("--identity", self.identity, "app", self.root / "Missing.app")
        self.assertEqual(missing_app.returncode, 1)
        self.assertIn("app bundle not found", missing_app.stderr)

        not_app = support.write_bytes(self.root / "file.txt", b"x")
        wrong_type = self.run_macos("--identity", self.identity, "app", not_app)
        self.assertEqual(wrong_type.returncode, 1)
        self.assertIn(".app", wrong_type.stderr)

        help_result = self.run_macos("--help")
        self.assertEqual(help_result.returncode, 0)
        self.assertIn("Usage", help_result.stdout)


@unittest.skipUnless(BASH and POSIX, "bash is required for checksum script tests")
class SignChecksumsShTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.dist = self.root / "dist"
        self.dist.mkdir()
        support.write_bytes(self.dist / "formularly-0.3.0.6-source.tar.gz", b"\x1f\x8bdata")

    def test_help_and_missing_inputs(self):
        help_result = support.run_command(
            [BASH, support.SCRIPTS / "sign_checksums.sh", "--help"]
        )
        self.assertEqual(help_result.returncode, 0)
        self.assertIn("Usage", help_result.stdout)

        no_args = support.run_command([BASH, support.SCRIPTS / "sign_checksums.sh"])
        self.assertEqual(no_args.returncode, 2)

        no_checksums = support.run_command(
            [BASH, support.SCRIPTS / "sign_checksums.sh", self.dist]
        )
        self.assertEqual(no_checksums.returncode, 1)
        self.assertIn("formularly_release.py", no_checksums.stderr)

        disabled = support.run_command(
            [BASH, support.SCRIPTS / "sign_checksums.sh", "--no-gpg", self.dist]
        )
        self.assertEqual(disabled.returncode, 2)
        self.assertIn("disabled", disabled.stderr)

    def test_verify_without_signatures_fails(self):
        support.run_tool("checksums", self.dist, "--algorithm", "sha256")
        result = support.run_command(
            [BASH, support.SCRIPTS / "sign_checksums.sh", "--verify", self.dist]
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("no signature files", result.stderr)

    @unittest.skipUnless(GPG, "gpg is required")
    def test_gpg_sign_and_verify(self):
        made = create_gpg_home()
        if made is None:
            self.skipTest("gpg could not create a test key")
        home, fpr = made
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        env = os.environ.copy()
        env["GNUPGHOME"] = home
        support.run_tool("checksums", self.dist, "--algorithm", "sha256")
        signed = support.run_command(
            [BASH, support.SCRIPTS / "sign_checksums.sh", "--gpg", GPG, "--gpg-key", fpr, self.dist],
            env=env,
        )
        self.assertEqual(signed.returncode, 0, signed.stdout + signed.stderr)
        self.assertTrue((self.dist / "SHA256SUMS.asc").is_file())
        verified = support.run_command(
            [BASH, support.SCRIPTS / "sign_checksums.sh", "--verify", "--gpg", GPG, self.dist],
            env=env,
        )
        self.assertEqual(verified.returncode, 0, verified.stdout + verified.stderr)
        (self.dist / "SHA256SUMS.asc").write_text("broken\n", encoding="utf-8")
        broken = support.run_command(
            [BASH, support.SCRIPTS / "sign_checksums.sh", "--verify", "--gpg", GPG, self.dist],
            env=env,
        )
        self.assertEqual(broken.returncode, 1)

    @unittest.skipUnless(MINISIGN, "minisign is required")
    def test_minisign_sign_and_verify(self):
        keys = self.root / "keys"
        keys.mkdir()
        gen = support.run_command(
            [MINISIGN, "-G", "-p", keys / "formularly.pub", "-s", keys / "formularly.key", "-W"]
        )
        if gen.returncode != 0:
            self.skipTest("minisign could not create a key pair")
        support.run_tool("checksums", self.dist, "--algorithm", "sha256")
        signed = support.run_command(
            [
                BASH,
                support.SCRIPTS / "sign_checksums.sh",
                "--no-gpg",
                "--minisign",
                MINISIGN,
                "--minisign-key",
                keys / "formularly.key",
                self.dist,
            ]
        )
        self.assertEqual(signed.returncode, 0, signed.stdout + signed.stderr)
        self.assertTrue((self.dist / "SHA256SUMS.minisig").is_file())
        verified = support.run_command(
            [
                BASH,
                support.SCRIPTS / "sign_checksums.sh",
                "--verify",
                "--minisign",
                MINISIGN,
                "--minisign-pub",
                keys / "formularly.pub",
                self.dist,
            ]
        )
        self.assertEqual(verified.returncode, 0, verified.stdout + verified.stderr)
        (self.dist / "SHA256SUMS.minisig").write_text("broken\n", encoding="utf-8")
        broken = support.run_command(
            [
                BASH,
                support.SCRIPTS / "sign_checksums.sh",
                "--verify",
                "--minisign",
                MINISIGN,
                "--minisign-pub",
                keys / "formularly.pub",
                self.dist,
            ]
        )
        self.assertEqual(broken.returncode, 1)


@unittest.skipUnless(PWSH and POSIX, "PowerShell 7 is required for PowerShell script tests")
class PowerShellScriptTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.env = os.environ.copy()

    def run_ps(self, script: str, *args, env=None):
        merged = self.env.copy()
        if env:
            merged.update(env)
        return support.run_command(
            [PWSH, "-NoLogo", "-NoProfile", "-File", support.SCRIPTS / script, *args],
            env=merged,
            timeout=180,
        )

    def test_ps1_files_parse_cleanly(self):
        command = (
            "$ok = $true; "
            "foreach ($f in Get-ChildItem -Path $env:PS_SCRIPT_DIR -Filter *.ps1) { "
            "  $tokens = $null; $errors = $null; "
            "  [System.Management.Automation.Language.Parser]::ParseFile($f.FullName, [ref]$tokens, [ref]$errors) | Out-Null; "
            "  if ($errors.Count -gt 0) { $ok = $false; Write-Host \"ERR $($f.Name): $($errors[0].Message)\" } "
            "}; if (-not $ok) { exit 1 }"
        )
        result = support.run_command(
            [PWSH, "-NoLogo", "-NoProfile", "-Command", command],
            env={"PS_SCRIPT_DIR": str(support.SCRIPTS)},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), "")

    def make_mock_signtool(self) -> tuple[Path, Path]:
        bin_dir = self.root / "bin"
        log = self.root / "signtool.log"
        mock = support.write_executable(
            bin_dir / "signtool",
            "#!/usr/bin/env bash\n"
            f"LOG='{log}'\n"
            "{\n"
            "  printf 'signtool'\n"
            "  for arg in \"$@\"; do printf ' [%s]' \"$arg\"; done\n"
            "  printf '\\n'\n"
            "} >> \"$LOG\"\n"
            "if [ \"${MOCK_SIGNTOOL_FAIL:-0}\" = \"1\" ]; then echo 'mock failure' >&2; exit 1; fi\n"
            "echo 'Successfully signed'\n"
            "exit 0\n",
        )
        return mock, log

    def test_sign_windows_ps1_with_mock_signtool(self):
        mock, log = self.make_mock_signtool()
        target = support.make_pe(self.root / "Formularly-0.3.0.6-win-x64.exe")
        pfx = support.write_bytes(self.root / "codesign.pfx", b"pfx")
        result = self.run_ps(
            "sign_windows.ps1",
            "-Path",
            target,
            "-PfxPath",
            pfx,
            "-PfxPassword",
            "secretpw",
            "-Signtool",
            mock,
            "-TimestampUrl",
            "http://timestamp.example.invalid",
            "-Description",
            "Formularly",
            "-Url",
            "https://example.invalid/formularly",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = log_lines(log)
        self.assertEqual(len(lines), 2)
        self.assertIn("[sign]", lines[0])
        self.assertIn("[/fd] [sha256]", lines[0])
        self.assertIn("[/tr] [http://timestamp.example.invalid] [/td] [sha256]", lines[0])
        self.assertIn("[/d] [Formularly]", lines[0])
        self.assertIn("[/du] [https://example.invalid/formularly]", lines[0])
        self.assertIn(f"[/f] [{pfx}] [/p] [secretpw]", lines[0])
        self.assertTrue(lines[0].endswith(f"[{target}]"))
        self.assertIn(f"[verify] [/pa] [/v] [{target}]", lines[1])
        self.assertNotIn("secretpw", result.stdout)

    def test_sign_windows_ps1_env_password_thumbprint_and_switches(self):
        mock, log = self.make_mock_signtool()
        target = support.make_pe(self.root / "app.exe")
        pfx = support.write_bytes(self.root / "codesign.pfx", b"pfx")
        env_result = self.run_ps(
            "sign_windows.ps1",
            "-Path",
            target,
            "-PfxPath",
            pfx,
            "-Signtool",
            mock,
            "-SkipTimestamp",
            "-SkipVerify",
            env={"FORMULARLY_SIGN_PFX_PASSWORD": "env-secret"},
        )
        self.assertEqual(env_result.returncode, 0, env_result.stdout + env_result.stderr)
        line = log_lines(log)[0]
        self.assertIn("[/p] [env-secret]", line)
        self.assertNotIn("[/tr]", line)
        self.assertEqual(len(log_lines(log)), 1)

        log.write_text("", encoding="utf-8")
        thumb = self.run_ps(
            "sign_windows.ps1",
            "-Path",
            target,
            "-Thumbprint",
            "01 23 45 67 89 ab cd ef 01 23 45 67 89 ab cd ef 01 23 45 67",
            "-Signtool",
            mock,
            "-VerifyOnly",
        )
        self.assertEqual(thumb.returncode, 0, thumb.stdout + thumb.stderr)
        self.assertEqual(log_lines(log), [f"signtool [verify] [/pa] [/v] [{target}]"])

        log.write_text("", encoding="utf-8")
        sign_thumb = self.run_ps(
            "sign_windows.ps1",
            "-Path",
            target,
            "-Thumbprint",
            "0123456789abcdef0123456789abcdef01234567",
            "-Signtool",
            mock,
            "-SkipVerify",
        )
        self.assertEqual(sign_thumb.returncode, 0, sign_thumb.stdout + sign_thumb.stderr)
        self.assertIn(
            "[/sha1] [0123456789ABCDEF0123456789ABCDEF01234567]",
            log_lines(log)[0],
        )

    def test_sign_windows_ps1_directory_and_failure_cases(self):
        mock, log = self.make_mock_signtool()
        outdir = self.root / "out"
        support.make_pe(outdir / "a.exe")
        support.write_bytes(outdir / "b.msi", b"msi")
        support.write_bytes(outdir / "c.dll", b"dll")
        support.write_bytes(outdir / "notes.txt", b"text")
        pfx = support.write_bytes(self.root / "codesign.pfx", b"pfx")
        result = self.run_ps(
            "sign_windows.ps1",
            "-Path",
            outdir,
            "-Recurse",
            "-PfxPath",
            pfx,
            "-PfxPassword",
            "pw",
            "-Signtool",
            mock,
            "-SkipVerify",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = log_lines(log)
        self.assertEqual(len(lines), 3)
        self.assertIn("a.exe", lines[0])
        self.assertIn("b.msi", lines[1])
        self.assertIn("c.dll", lines[2])

        log.write_text("", encoding="utf-8")
        failed = self.run_ps(
            "sign_windows.ps1",
            "-Path",
            outdir / "a.exe",
            "-PfxPath",
            pfx,
            "-PfxPassword",
            "pw",
            "-Signtool",
            mock,
            env={"MOCK_SIGNTOOL_FAIL": "1"},
        )
        self.assertEqual(failed.returncode, 1)
        self.assertIn("sign failed", failed.stdout + failed.stderr)

        missing_bundle = self.run_ps(
            "sign_windows.ps1",
            "-Path",
            outdir / "a.exe",
            "-PfxPath",
            self.root / "missing.pfx",
            "-PfxPassword",
            "pw",
            "-Signtool",
            mock,
        )
        self.assertEqual(missing_bundle.returncode, 1)
        self.assertIn("not found", missing_bundle.stdout + missing_bundle.stderr)

        no_credentials = self.run_ps(
            "sign_windows.ps1", "-Path", outdir / "a.exe", "-Signtool", mock,
            env={"FORMULARLY_SIGN_THUMBPRINT": ""},
        )
        self.assertEqual(no_credentials.returncode, 1)
        self.assertIn("Thumbprint", no_credentials.stdout + no_credentials.stderr)

        bad_thumbprint = self.run_ps(
            "sign_windows.ps1",
            "-Path",
            outdir / "a.exe",
            "-Thumbprint",
            "ABC",
            "-Signtool",
            mock,
        )
        self.assertEqual(bad_thumbprint.returncode, 1)
        self.assertIn("40 hexadecimal", bad_thumbprint.stdout + bad_thumbprint.stderr)

    @unittest.skipUnless(GPG, "gpg is required")
    def test_sign_checksums_ps1_gpg(self):
        made = create_gpg_home()
        if made is None:
            self.skipTest("gpg could not create a test key")
        home, fpr = made
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        dist = self.root / "dist"
        dist.mkdir()
        support.write_bytes(dist / "formularly-0.3.0.6-source.tar.gz", b"\x1f\x8bdata")
        env = {"GNUPGHOME": home}
        signed = self.run_ps(
            "sign_checksums.ps1",
            "-Path",
            dist,
            "-Generate",
            "-GpgKey",
            fpr,
            "-GpgPath",
            GPG,
            "-Python",
            sys.executable,
            env=env,
        )
        self.assertEqual(signed.returncode, 0, signed.stdout + signed.stderr)
        self.assertTrue((dist / "SHA256SUMS.asc").is_file())
        self.assertTrue((dist / "SHA512SUMS.asc").is_file())
        verified = self.run_ps(
            "sign_checksums.ps1", "-Path", dist, "-Verify", "-GpgPath", GPG, env=env
        )
        self.assertEqual(verified.returncode, 0, verified.stdout + verified.stderr)
        support.write_bytes(dist / "formularly-0.3.0.6-source.tar.gz", b"tampered")
        tool_verify = support.run_tool(
            "verify", dist, "--gpg-homedir", home, env=env
        )
        self.assertEqual(tool_verify.returncode, 1)

        missing = self.root / "missing-checksums"
        missing.mkdir()
        support.write_bytes(missing / "a.bin", b"a")
        no_sums = self.run_ps("sign_checksums.ps1", "-Path", missing, "-Verify", env=env)
        self.assertEqual(no_sums.returncode, 1)
        self.assertIn("No SHA256SUMS", no_sums.stdout + no_sums.stderr)

    @unittest.skipUnless(MINISIGN, "minisign is required")
    def test_sign_checksums_ps1_minisign(self):
        keys = self.root / "keys"
        keys.mkdir()
        gen = support.run_command(
            [MINISIGN, "-G", "-p", keys / "formularly.pub", "-s", keys / "formularly.key", "-W"]
        )
        if gen.returncode != 0:
            self.skipTest("minisign could not create a key pair")
        dist = self.root / "dist"
        dist.mkdir()
        support.write_bytes(dist / "a.bin", b"alpha")
        support.run_tool("checksums", dist, "--algorithm", "sha256")
        signed = self.run_ps(
            "sign_checksums.ps1",
            "-Path",
            dist,
            "-NoGpg",
            "-MinisignKey",
            keys / "formularly.key",
            "-MinisignPath",
            MINISIGN,
        )
        self.assertEqual(signed.returncode, 0, signed.stdout + signed.stderr)
        self.assertTrue((dist / "SHA256SUMS.minisig").is_file())
        verified = self.run_ps(
            "sign_checksums.ps1",
            "-Path",
            dist,
            "-Verify",
            "-MinisignPublicKey",
            keys / "formularly.pub",
            "-MinisignPath",
            MINISIGN,
        )
        self.assertEqual(verified.returncode, 0, verified.stdout + verified.stderr)

    def test_make_test_cert_ps1_requires_windows_cmdlet(self):
        result = self.run_ps("make_test_cert.ps1", "-OutDir", self.root / "certs")
        self.assertEqual(result.returncode, 1)
        combined = result.stdout + result.stderr
        self.assertIn("New-SelfSignedCertificate", combined)


if __name__ == "__main__":
    unittest.main()
