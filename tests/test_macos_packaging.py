#!/usr/bin/env python3
"""Checks for the macOS application bundle, launchers and signing scripts."""
from __future__ import annotations

import os
import plistlib
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MACOS = REPO / "packaging" / "macos"
IS_WINDOWS = os.name == "nt"
requires_posix_shell = unittest.skipIf(
    IS_WINDOWS, "macOS bundle scripts need a POSIX shell and executable bits"
)
IDENTITY = "Developer ID Application: Formularly (TEAMID)"

SHELL_SCRIPTS = [
    "common.sh",
    "build_app.sh",
    "sign.sh",
    "notarize.sh",
    "staple.sh",
    "verify.sh",
    "register.sh",
    "install-office.sh",
    "Formularly.command",
    "launcher/Formularly",
    "launcher/formularly-open",
]
EXECUTABLES = [
    "build_app.sh",
    "sign.sh",
    "notarize.sh",
    "staple.sh",
    "verify.sh",
    "register.sh",
    "install-office.sh",
    "Formularly.command",
    "launcher/Formularly",
    "launcher/formularly-open",
]
COMMANDS_WITH_HELP = [
    "build_app.sh",
    "sign.sh",
    "notarize.sh",
    "staple.sh",
    "verify.sh",
    "register.sh",
    "install-office.sh",
]


def product_version() -> str:
    source = REPO / "native" / "crates" / "formularly-core" / "src" / "lib.rs"
    if source.is_file():
        match = re.search(r'PRODUCT_VERSION:\s*&str\s*=\s*"([^"]+)"', source.read_text(encoding="utf-8"))
        if match:
            return match.group(1)
    return "0.4.1.0"


def clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("FORMULARLY_"):
            del env[key]
    env["LC_ALL"] = "C"
    if extra:
        env.update(extra)
    return env


def run(args: list[str], env: dict[str, str] | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        cwd=str(cwd) if cwd else None,
        env=env if env is not None else clean_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def write_executable(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return path


def make_stub_binary(path: Path) -> Path:
    return write_executable(
        path,
        "#!/bin/sh\n"
        "if [ -n \"${STUB_LOG:-}\" ]; then\n"
        "  {\n"
        "    printf 'args:'\n"
        "    for arg in \"$@\"; do printf ' [%s]' \"$arg\"; done\n"
        "    printf '\\n'\n"
        "    printf 'root: %s\\n' \"${FORMULARLY_ROOT:-}\"\n"
        "  } >> \"$STUB_LOG\"\n"
        "fi\n"
        "exit \"${STUB_EXIT:-0}\"\n",
    )


def make_fake_repo(base: Path, version: str | None = None) -> Path:
    version = version or product_version()
    repo = base / "checkout"
    (repo / "app" / "js" / "core").mkdir(parents=True, exist_ok=True)
    (repo / "app" / "index.html").write_text("<!doctype html><title>Formularly</title>\n", encoding="utf-8")
    (repo / "app" / "js" / "core" / "engine.js").write_text("export const VERSION = '1';\n", encoding="utf-8")
    (repo / "office" / "word-addin").mkdir(parents=True, exist_ok=True)
    (repo / "office" / "word-addin" / "manifest.xml").write_text("<OfficeApp/>\n", encoding="utf-8")
    (repo / "data").mkdir(parents=True, exist_ok=True)
    (repo / "data" / "elements.json").write_text("{}\n", encoding="utf-8")
    generated = repo / "integrations" / "word-automation" / "generated"
    for rel, text in (
        ("mac/FormularlyWord.applescript", "-- Word hook\n"),
        ("mac/FormularlyPowerPoint.applescript", "-- PowerPoint hook\n"),
        ("mac/FormularlyClipboard.js", "// clipboard helper\n"),
        ("vba/Formularly.bas", "Attribute VB_Name = \"Formularly\"\n"),
        ("powerpoint-mac/FormularlyPowerPoint.bas", "Attribute VB_Name = \"FormularlyPowerPoint\"\n"),
    ):
        target = generated / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    core = repo / "native" / "crates" / "formularly-core" / "src"
    core.mkdir(parents=True, exist_ok=True)
    (core / "lib.rs").write_text(f'pub const PRODUCT_VERSION: &str = "{version}";\n', encoding="utf-8")
    (repo / "native" / "crates" / "formularly-cli" / "src").mkdir(parents=True, exist_ok=True)
    (repo / "Cargo.toml").write_text('[workspace]\nmembers = ["native/crates/*"]\n', encoding="utf-8")
    (repo / "LICENSE").write_text("MIT License\n", encoding="utf-8")
    (repo / "README.md").write_text("# Formularly\n", encoding="utf-8")
    return repo


def make_app(base: Path, name: str = "Formularly.app", binary_text: str | None = None) -> Path:
    app = base / name
    macos = app / "Contents" / "MacOS"
    resources = app / "Contents" / "Resources"
    frameworks = app / "Contents" / "Frameworks"
    macos.mkdir(parents=True, exist_ok=True)
    (resources / "app").mkdir(parents=True, exist_ok=True)
    (resources / "app" / "index.html").write_text("<!doctype html>\n", encoding="utf-8")
    info = {
        "CFBundleName": "Formularly",
        "CFBundleDisplayName": "Formularly",
        "CFBundleIdentifier": "com.formularly.app",
        "CFBundleExecutable": "Formularly",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": product_version(),
        "CFBundleVersion": product_version(),
    }
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    write_executable(macos / "Formularly", "#!/bin/sh\nexit 0\n")
    write_executable(macos / "formularly-bin", binary_text if binary_text is not None else "#!/bin/sh\nexit 0\n")
    write_executable(macos / "formularly-open", "#!/bin/sh\nexit 0\n")
    write_executable(frameworks / "libffmpeg.dylib", "dylib\n")
    write_executable(frameworks / "Example.framework" / "Versions" / "A" / "Example", "framework\n")
    write_executable(frameworks / "Helper.app" / "Contents" / "MacOS" / "Helper", "helper\n")
    return app


def install_mocks(bin_dir: Path, log: Path) -> None:
    bin_dir.mkdir(parents=True, exist_ok=True)
    template = (
        "#!/bin/sh\n"
        "printf '%s %s\\n' '{0}' \"$*\" >> {1}\n"
        "exit 0\n"
    )
    for tool in ("codesign", "spctl", "xcrun", "ditto", "pkgutil"):
        write_executable(bin_dir / tool, template.format(tool, shlex.quote(str(log))))
    write_executable(
        bin_dir / "lipo",
        "#!/bin/sh\n"
        f"printf 'lipo %s\\n' \"$*\" >> {shlex.quote(str(log))}\n"
        "out=\"\"\n"
        "prev=\"\"\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"-output\" ]; then out=\"$arg\"; fi\n"
        "  prev=\"$arg\"\n"
        "done\n"
        "[ -n \"$out\" ] && printf 'universal-binary' > \"$out\"\n"
        "exit 0\n",
    )


def log_lines(log: Path) -> list[str]:
    if not log.exists():
        return []
    return [line for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]


class ShellSyntaxTests(unittest.TestCase):
    @requires_posix_shell
    def test_bash_syntax(self):
        for rel in SHELL_SCRIPTS:
            path = MACOS / rel
            self.assertTrue(path.is_file(), path)
            result = run(["bash", "-n", str(path)])
            self.assertEqual(result.returncode, 0, f"{rel}: {result.stderr}")

    @unittest.skipIf(IS_WINDOWS, "POSIX executable bits are not available on Windows")
    def test_scripts_are_executable(self):
        for rel in EXECUTABLES:
            mode = (MACOS / rel).stat().st_mode
            self.assertTrue(mode & stat.S_IXUSR, f"{rel} is not executable")

    def test_runtime_scripts_do_not_call_python(self):
        for rel in SHELL_SCRIPTS:
            text = (MACOS / rel).read_text(encoding="utf-8")
            self.assertNotRegex(text.lower(), r"\bpython[0-9.]*\b", rel)

    @requires_posix_shell
    def test_help_output(self):
        for rel in COMMANDS_WITH_HELP:
            result = run(["bash", str(MACOS / rel), "--help"])
            self.assertEqual(result.returncode, 0, f"{rel}: {result.stderr}")
            self.assertIn("Usage:", result.stdout, rel)

    @requires_posix_shell
    def test_shellcheck_when_installed(self):
        shellcheck = shutil.which("shellcheck")
        if not shellcheck:
            self.skipTest("shellcheck is not installed")
        paths = [str(MACOS / rel) for rel in SHELL_SCRIPTS]
        result = run([shellcheck, "-x", "-P", str(MACOS), "-s", "bash", *paths])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class InfoPlistTests(unittest.TestCase):
    def test_template_placeholders(self):
        template = (MACOS / "Info.plist.in").read_text(encoding="utf-8")
        for placeholder in ("@VERSION@", "@BUNDLE_ID@", "@APP_NAME@", "@EXECUTABLE@", "@MINIMUM_SYSTEM@"):
            self.assertIn(placeholder, template)

    @requires_posix_shell
    def test_checked_in_plist_matches_template_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "Info.plist"
            script = (
                "set -eu\n"
                f". {shlex.quote(str(MACOS / 'common.sh'))}\n"
                f"render_plist {shlex.quote(str(MACOS / 'Info.plist.in'))} {shlex.quote(str(output))} "
                f"{shlex.quote(product_version())} com.formularly.app Formularly Formularly 11.0\n"
            )
            result = run(["bash", "-c", script])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(output.read_bytes(), (MACOS / "Info.plist").read_bytes())

    def test_rendered_plist_declarations(self):
        data = plistlib.loads((MACOS / "Info.plist").read_bytes())
        version = product_version()
        self.assertEqual(data["CFBundleName"], "Formularly")
        self.assertEqual(data["CFBundleDisplayName"], "Formularly")
        self.assertEqual(data["CFBundleIdentifier"], "com.formularly.app")
        self.assertEqual(data["CFBundleExecutable"], "Formularly")
        self.assertEqual(data["CFBundlePackageType"], "APPL")
        self.assertEqual(data["CFBundleShortVersionString"], version)
        self.assertEqual(data["CFBundleVersion"], version)
        self.assertEqual(data["CFBundleIconFile"], "formularly.icns")
        self.assertEqual(data["NSPrincipalClass"], "NSApplication")
        self.assertTrue(data["NSHighResolutionCapable"])
        self.assertEqual(data["LSMinimumSystemVersion"], "11.0")
        self.assertTrue(data["LSMultipleInstancesProhibited"])
        self.assertEqual(data["LSApplicationCategoryType"], "public.app-category.education")
        self.assertTrue(data["NSAppTransportSecurity"]["NSAllowsLocalNetworking"])

        url_types = data["CFBundleURLTypes"]
        self.assertEqual(len(url_types), 1)
        self.assertEqual(url_types[0]["CFBundleURLName"], "com.formularly.app.url")
        self.assertEqual(url_types[0]["CFBundleTypeRole"], "Viewer")
        self.assertEqual(url_types[0]["CFBundleURLSchemes"], ["formularly"])

        document_types = data["CFBundleDocumentTypes"]
        self.assertEqual(len(document_types), 1)
        self.assertEqual(document_types[0]["CFBundleTypeName"], "Formularly Equation")
        self.assertEqual(document_types[0]["CFBundleTypeRole"], "Editor")
        self.assertEqual(document_types[0]["LSHandlerRank"], "Owner")
        self.assertEqual(document_types[0]["LSItemContentTypes"], ["com.formularly.equation"])
        self.assertEqual(document_types[0]["CFBundleTypeExtensions"], ["eqe", "fqeq"])
        self.assertEqual(document_types[0]["CFBundleTypeIconFile"], "formularly-eqe.icns")

        exported = data["UTExportedTypeDeclarations"]
        self.assertEqual(len(exported), 2)
        self.assertEqual(exported[0]["UTTypeIdentifier"], "com.formularly.equation")
        self.assertEqual(exported[0]["UTTypeDescription"], "Formularly Equation")
        self.assertEqual(exported[0]["UTTypeConformsTo"], ["public.data", "public.json"])
        tags = exported[0]["UTTypeTagSpecification"]
        self.assertEqual(tags["public.filename-extension"], ["eqe", "fqeq"])
        self.assertEqual(tags["public.mime-type"], ["application/vnd.formularly.equation+json"])
        self.assertEqual(exported[1]["UTTypeIdentifier"], "org.formularly.equation")
        self.assertEqual(exported[1]["UTTypeDescription"], "Formularly Equation Clipboard Payload")
        self.assertEqual(exported[1]["UTTypeConformsTo"], ["public.data", "public.json"])
        self.assertEqual(exported[1]["UTTypeTagSpecification"], {})

    @requires_posix_shell
    def test_render_escapes_xml_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "Info.plist"
            script = (
                "set -eu\n"
                f". {shlex.quote(str(MACOS / 'common.sh'))}\n"
                f"render_plist {shlex.quote(str(MACOS / 'Info.plist.in'))} {shlex.quote(str(output))} "
                "'1.2.3' 'com.example.app' 'Formularly & Friends <Pro>' 'Formularly' '12.0'\n"
            )
            result = run(["bash", "-c", script])
            self.assertEqual(result.returncode, 0, result.stderr)
            data = plistlib.loads(output.read_bytes())
            self.assertEqual(data["CFBundleName"], "Formularly & Friends <Pro>")
            self.assertEqual(data["CFBundleIdentifier"], "com.example.app")
            self.assertEqual(data["CFBundleShortVersionString"], "1.2.3")
            self.assertEqual(data["LSMinimumSystemVersion"], "12.0")

    def test_no_stale_product_version(self):
        for path in MACOS.rglob("*"):
            if not path.is_file() or path.suffix in (".icns",):
                continue
            self.assertNotIn("0.3.0." + "0", path.read_text(encoding="utf-8", errors="replace"), path)


@requires_posix_shell
class BuildAppTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.fake_repo = make_fake_repo(self.root)
        self.stub = make_stub_binary(self.root / "formularly")
        self.output = self.root / "dist"
        self.env = clean_env({"FORMULARLY_REPO": str(self.fake_repo), "TMPDIR": str(self.root)})

    def build(self, *args: str) -> subprocess.CompletedProcess:
        return run(["bash", str(MACOS / "build_app.sh"), *args], env=self.env)

    def test_dry_run_plan(self):
        result = self.build(
            "--binary", str(self.stub), "--output", str(self.output), "--arch", "universal",
            "--arm64", str(self.root / "arm64"), "--x64", str(self.root / "x64"),
            "--zip", "--dmg", "--shell-launcher", "--dry-run",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.output.exists())
        self.assertIn("Formularly.app", result.stdout)
        self.assertIn("lipo -create", result.stdout)
        self.assertIn("ditto -c -k --keepParent", result.stdout)
        self.assertIn("hdiutil create", result.stdout)
        self.assertIn("formularly.icns", (MACOS / "README.md").read_text(encoding="utf-8"))

    def test_cargo_dry_run(self):
        result = self.build("--output", str(self.output), "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("cargo build", result.stdout)
        self.assertIn("formularly-cli", result.stdout)

    def test_assemble_bundle(self):
        result = self.build("--binary", str(self.stub), "--output", str(self.output), "--shell-launcher")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        app = self.output / "Formularly.app"
        self.assertTrue(app.is_dir())
        self.assertEqual((app / "Contents" / "PkgInfo").read_bytes(), b"APPL????")
        data = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
        self.assertEqual(data["CFBundleShortVersionString"], product_version())
        self.assertEqual(data["CFBundleExecutable"], "Formularly")
        executable = app / "Contents" / "MacOS" / "Formularly"
        binary = app / "Contents" / "MacOS" / "formularly-bin"
        helper = app / "Contents" / "MacOS" / "formularly-open"
        for path in (executable, binary, helper):
            self.assertTrue(path.is_file(), path)
            self.assertTrue(path.stat().st_mode & stat.S_IXUSR, path)
        self.assertEqual(binary.read_bytes(), self.stub.read_bytes())
        self.assertIn("FORMULARLY_ROOT", executable.read_text(encoding="utf-8"))
        self.assertIn("open-file", helper.read_text(encoding="utf-8"))
        resources = app / "Contents" / "Resources"
        self.assertEqual((resources / "app" / "index.html").read_text(encoding="utf-8"), "<!doctype html><title>Formularly</title>\n")
        self.assertTrue((resources / "app" / "js" / "core" / "engine.js").is_file())
        self.assertTrue((resources / "office" / "word-addin" / "manifest.xml").is_file())
        self.assertTrue((resources / "office" / "mac" / "FormularlyWord.applescript").is_file())
        self.assertTrue((resources / "office" / "mac" / "FormularlyPowerPoint.applescript").is_file())
        self.assertTrue((resources / "office" / "mac" / "FormularlyClipboard.js").is_file())
        self.assertTrue((resources / "office" / "mac" / "vba" / "Formularly.bas").is_file())
        self.assertTrue((resources / "office" / "mac" / "powerpoint-mac" / "FormularlyPowerPoint.bas").is_file())
        self.assertTrue((resources / "office" / "mac" / "install-office.sh").stat().st_mode & stat.S_IXUSR)
        self.assertTrue((resources / "data" / "elements.json").is_file())
        for name in ("formularly.icns", "formularly-eqe.icns", "LICENSE", "README.md"):
            self.assertTrue((resources / name).is_file(), name)
        self.assertEqual((resources / "LICENSE").read_text(encoding="utf-8"), "MIT License\n")

    def test_bundle_launcher_sets_root_and_filters_process_serial(self):
        result = self.build("--binary", str(self.stub), "--output", str(self.output), "--shell-launcher")
        self.assertEqual(result.returncode, 0, result.stderr)
        app = self.output / "Formularly.app"
        log = self.root / "launcher.log"
        env = clean_env({"STUB_LOG": str(log)})
        result = run([str(app / "Contents" / "MacOS" / "Formularly"), "-psn_0_12345", "--version"], env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = log_lines(log)
        self.assertEqual(lines[0], "args: [--version]")
        self.assertEqual(lines[1], f"root: {(app / 'Contents' / 'Resources').resolve()}")

        log.unlink()
        env = clean_env({"STUB_LOG": str(log), "FORMULARLY_ROOT": "/custom/root"})
        result = run([str(app / "Contents" / "MacOS" / "Formularly")], env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(log_lines(log), ["args:", "root: /custom/root"])

    def test_formularly_open_helper(self):
        result = self.build("--binary", str(self.stub), "--output", str(self.output), "--shell-launcher")
        self.assertEqual(result.returncode, 0, result.stderr)
        helper = self.output / "Formularly.app" / "Contents" / "MacOS" / "formularly-open"
        log = self.root / "helper.log"
        env = clean_env({"STUB_LOG": str(log)})
        result = run([str(helper), "formularly://edit?latex=x"], env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = run([str(helper), "/tmp/equation.eqe"], env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = run([str(helper), "open-file", "/tmp/other.eqe"], env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = run([str(helper)], env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        args = [line for line in log_lines(log) if line.startswith("args:")]
        self.assertEqual(
            args,
            [
                "args: [open] [formularly://edit?latex=x]",
                "args: [open-file] [/tmp/equation.eqe]",
                "args: [open-file] [/tmp/other.eqe]",
                "args: [serve]",
            ],
        )

    def test_custom_bundle_settings(self):
        result = self.build(
            "--binary", str(self.stub), "--output", str(self.output),
            "--version", "1.2.3", "--bundle-id", "org.example.formularly",
            "--app-name", "Formularly Test", "--minimum-system", "12.0", "--shell-launcher",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        app = self.output / "Formularly Test.app"
        data = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
        self.assertEqual(data["CFBundleName"], "Formularly Test")
        self.assertEqual(data["CFBundleIdentifier"], "org.example.formularly")
        self.assertEqual(data["CFBundleShortVersionString"], "1.2.3")
        self.assertEqual(data["LSMinimumSystemVersion"], "12.0")
        self.assertEqual(data["CFBundleExecutable"], "Formularly")
        self.assertTrue((app / "Contents" / "MacOS" / "Formularly").is_file())

    def test_default_version_comes_from_core_crate(self):
        result = self.build("--binary", str(self.stub), "--output", str(self.output), "--shell-launcher")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = plistlib.loads((self.output / "Formularly.app" / "Contents" / "Info.plist").read_bytes())
        self.assertEqual(data["CFBundleShortVersionString"], product_version())

    def test_universal_binary_with_lipo(self):
        bin_dir = self.root / "bin"
        log = self.root / "mock.log"
        install_mocks(bin_dir, log)
        arm64 = self.root / "arm64-formularly"
        x64 = self.root / "x64-formularly"
        write_executable(arm64, "#!/bin/sh\nexit 0\n# arm64\n")
        write_executable(x64, "#!/bin/sh\nexit 0\n# x64\n")
        env = self.env.copy()
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
        result = run(
            ["bash", str(MACOS / "build_app.sh"), "--arch", "universal",
             "--arm64", str(arm64), "--x64", str(x64),
             "--output", str(self.output), "--shell-launcher"],
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        binary = self.output / "Formularly.app" / "Contents" / "MacOS" / "formularly-bin"
        self.assertEqual(binary.read_bytes(), b"universal-binary")
        lines = log_lines(log)
        self.assertEqual(len(lines), 1)
        self.assertIn("lipo -create", lines[0])
        self.assertIn(str(arm64), lines[0])
        self.assertIn(str(x64), lines[0])
        self.assertEqual(list(self.output.glob(".formularly-universal.*")), [])

    def test_missing_binary_and_bad_version(self):
        result = self.build("--binary", str(self.root / "missing"), "--output", str(self.output))
        self.assertEqual(result.returncode, 1)
        self.assertIn("executable not found", result.stderr)
        result = self.build("--binary", str(self.stub), "--output", str(self.output), "--version", "bogus")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Product version", result.stderr)
        result = self.build("--unknown-option")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown option", result.stderr)

    def test_swift_launcher_requires_swiftc(self):
        env = self.env.copy()
        env["PATH"] = "/usr/bin:/bin"
        if shutil.which("swiftc", path="/usr/bin:/bin"):
            self.skipTest("swiftc is installed in the minimal path")
        result = run(
            ["bash", str(MACOS / "build_app.sh"), "--binary", str(self.stub),
             "--output", str(self.output), "--swift-launcher"],
            env=env,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("swiftc was not found", result.stderr)


@requires_posix_shell
class CommandLauncherTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.stub = make_stub_binary(self.root / "formularly")
        self.command = MACOS / "Formularly.command"

    def env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        base = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "TMPDIR": str(self.root)}
        if extra:
            base.update(extra)
        return clean_env(base)

    def test_print_command_with_binary(self):
        result = run(["bash", str(self.command), "--print-command", "--port", "9000"],
                     env=self.env({"FORMULARLY_BIN": str(self.stub)}))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"{self.stub} --port 9000\n")

    def test_print_command_with_app_bundle(self):
        app = make_app(self.root)
        result = run(["bash", str(self.command), "--print-command", "--version"],
                     env=self.env({"FORMULARLY_APP": str(app)}))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"{app}/Contents/MacOS/formularly-bin --version\n")
        result = run(["bash", str(self.command), "--app-mode", "--print-command", "--version"],
                     env=self.env({"FORMULARLY_APP": str(app)}))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"open -a {app} --args --version\n")
        result = run(["bash", str(self.command), "--app-mode", "--print-command"], env=self.env({"FORMULARLY_APP": str(app)}))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"open -a {app}\n")

    def test_console_runs_bundled_binary_with_resources(self):
        app = make_app(self.root, binary_text=self.stub.read_text(encoding="utf-8"))
        log = self.root / "stub.log"
        result = run(["bash", str(self.command), "--version"],
                     env=self.env({"FORMULARLY_APP": str(app), "STUB_LOG": str(log)}))
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = log_lines(log)
        self.assertEqual(lines[0], "args: [--version]")
        self.assertEqual(lines[1], f"root: {(app / 'Contents' / 'Resources').resolve()}")

    def test_explicit_binary_wins_over_app(self):
        app = make_app(self.root)
        result = run(["bash", str(self.command), "--print-command"],
                     env=self.env({"FORMULARLY_APP": str(app), "FORMULARLY_BIN": str(self.stub)}))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"{self.stub}\n")

    def test_distribution_layout_next_to_app(self):
        dist = self.root / "Formularly"
        dist.mkdir()
        app = make_app(dist)
        shutil.copy2(self.command, dist / "Formularly.command")
        result = run(["bash", str(dist / "Formularly.command"), "--print-command", "--port", "8800"], env=self.env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"{app}/Contents/MacOS/formularly-bin --port 8800\n")

    def test_command_launcher_runs_under_posix_sh(self):
        sh = shutil.which("sh")
        if not sh:
            self.skipTest("sh is not installed")
        syntax = run([sh, "-n", str(self.command)])
        self.assertEqual(syntax.returncode, 0, syntax.stderr)
        result = run([sh, str(self.command), "--print-command", "--version"],
                     env=self.env({"FORMULARLY_BIN": str(self.stub)}))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"{self.stub} --version\n")

    def test_missing_application_and_binary(self):
        if Path("/Applications/Formularly.app").exists():
            self.skipTest("a Formularly bundle is installed in /Applications")
        isolated = self.root / "isolated"
        isolated.mkdir()
        script = isolated / "Formularly.command"
        shutil.copy2(self.command, script)
        result = run(["bash", str(script), "--print-command"], env=self.env(), cwd=isolated)
        self.assertEqual(result.returncode, 1)
        self.assertIn("could not find Formularly.app", result.stderr)

    def test_app_mode_without_bundle(self):
        result = run(["bash", str(self.command), "--app-mode", "--print-command"],
                     env=self.env({"FORMULARLY_BIN": str(self.stub), "FORMULARLY_APP": str(self.root / "absent.app")}))
        self.assertEqual(result.returncode, 1)
        self.assertIn("--app-mode needs a Formularly.app bundle", result.stderr)

    def test_paths_with_spaces_are_quoted(self):
        spaced = self.root / "My Apps"
        app = make_app(spaced)
        result = run(["bash", str(self.command), "--app-mode", "--print-command", "--version"],
                     env=self.env({"FORMULARLY_APP": str(app)}))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"open -a '{app}' --args --version\n")
        result = run(["bash", str(self.command), "--print-command", "--version"],
                     env=self.env({"FORMULARLY_APP": str(app)}))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"'{app}/Contents/MacOS/formularly-bin' --version\n")

    def test_failure_status_is_propagated(self):
        result = run(["bash", str(self.command), "--version"],
                     env=self.env({"FORMULARLY_BIN": str(self.stub), "STUB_EXIT": "7"}))
        self.assertEqual(result.returncode, 7)
        self.assertIn("Formularly exited with code 7", result.stderr)


@requires_posix_shell
class SignTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.app = make_app(self.root)
        self.bin_dir = self.root / "bin"
        self.log = self.root / "mock.log"
        install_mocks(self.bin_dir, self.log)
        self.env = clean_env({"PATH": str(self.bin_dir) + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin")})

    def sign(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        return run(["bash", str(MACOS / "sign.sh"), *args], env=env if env is not None else self.env)

    def test_dry_run_orders_nested_code(self):
        result = self.sign("--dry-run", "--identity", IDENTITY, str(self.app))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(log_lines(self.log), [])
        lines = [line for line in result.stdout.splitlines() if line.startswith("+")]
        sign_lines = [line for line in lines if "codesign --force" in line]
        self.assertEqual(len(sign_lines), 4, sign_lines)
        self.assertIn("libffmpeg.dylib", sign_lines[0])
        self.assertIn("Example.framework", sign_lines[1])
        self.assertIn("Helper.app", sign_lines[2])
        self.assertTrue(sign_lines[3].endswith(f"-- {self.app}"))
        for line in sign_lines:
            self.assertIn("--options runtime", line)
            self.assertIn("--timestamp", line)
            self.assertIn(IDENTITY, line)
        self.assertTrue(any("codesign --verify --deep --strict --verbose=2" in line for line in lines))

    def test_sign_with_mock_tools(self):
        result = self.sign("--identity", IDENTITY, str(self.app))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = log_lines(self.log)
        sign_lines = [line for line in lines if line.startswith("codesign --force")]
        self.assertEqual(len(sign_lines), 4)
        self.assertIn("libffmpeg.dylib", sign_lines[0])
        self.assertIn("Example.framework", sign_lines[1])
        self.assertIn("Helper.app", sign_lines[2])
        self.assertTrue(sign_lines[3].endswith("-- " + str(self.app)))
        for line in sign_lines:
            self.assertNotIn("--entitlements", line)
        verify = [line for line in lines if line.startswith("codesign --verify")]
        self.assertEqual(len(verify), 1)
        self.assertIn("--deep --strict --verbose=2", verify[0])
        self.assertFalse([line for line in lines if line.startswith("spctl ")])

    def test_entitlements_only_on_bundle_and_assess(self):
        entitlements = self.root / "entitlements.plist"
        entitlements.write_text("<plist><dict/></plist>\n", encoding="utf-8")
        result = self.sign("--identity", IDENTITY, "--entitlements", str(entitlements), "--assess", str(self.app))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = log_lines(self.log)
        sign_lines = [line for line in lines if line.startswith("codesign --force")]
        self.assertNotIn("--entitlements", sign_lines[0])
        self.assertNotIn("--entitlements", sign_lines[1])
        self.assertIn(f"--entitlements {entitlements}", sign_lines[3])
        self.assertTrue(any(line.startswith("spctl -a -vvv -t exec") for line in lines))

    def test_no_timestamp_and_no_verify(self):
        result = self.sign("--identity", IDENTITY, "--no-timestamp", "--no-verify", str(self.app))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = log_lines(self.log)
        sign_lines = [line for line in lines if line.startswith("codesign --force")]
        self.assertTrue(sign_lines)
        for line in sign_lines:
            self.assertNotIn("--timestamp", line)
        self.assertFalse([line for line in lines if line.startswith("codesign --verify")])

    def test_environment_identity_and_errors(self):
        env = self.env.copy()
        env.pop("FORMULARLY_MACOS_IDENTITY", None)
        result = self.sign(str(self.app), env=env)
        self.assertEqual(result.returncode, 2)
        self.assertIn("FORMULARLY_MACOS_IDENTITY", result.stderr)

        env["FORMULARLY_MACOS_IDENTITY"] = IDENTITY
        result = self.sign(str(self.app), env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        result = self.sign("--identity", IDENTITY, str(self.root / "Missing.app"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("app bundle not found", result.stderr)

        not_app = self.root / "file.txt"
        not_app.write_text("x", encoding="utf-8")
        result = self.sign("--identity", IDENTITY, str(not_app))
        self.assertEqual(result.returncode, 1)
        self.assertIn("expected a .app bundle", result.stderr)

        result = self.sign("--identity", IDENTITY, "--entitlements", str(self.root / "missing.plist"), str(self.app))
        self.assertEqual(result.returncode, 1)
        self.assertIn("entitlements file not found", result.stderr)

        result = self.sign("--bogus", str(self.app))
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown option", result.stderr)


@requires_posix_shell
class NotarizeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.app = make_app(self.root)
        self.dmg = self.root / "Formularly.dmg"
        self.dmg.write_bytes(b"dmg")
        self.pkg = self.root / "Formularly.pkg"
        self.pkg.write_bytes(b"pkg")
        self.zip = self.root / "Formularly.zip"
        self.zip.write_bytes(b"zip")
        self.key = self.root / "AuthKey.p8"
        self.key.write_text("key\n", encoding="utf-8")
        self.bin_dir = self.root / "bin"
        self.log = self.root / "mock.log"
        install_mocks(self.bin_dir, self.log)
        self.env = clean_env({
            "PATH": str(self.bin_dir) + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"),
            "TMPDIR": str(self.root),
        })

    def notarize(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        return run(["bash", str(MACOS / "notarize.sh"), *args], env=env if env is not None else self.env)

    def test_profile_dry_run_app(self):
        result = self.notarize("--dry-run", "--profile", "formularly-notary", str(self.app))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(log_lines(self.log), [])
        self.assertIn("+ ditto -c -k --keepParent", result.stdout)
        self.assertIn("+ xcrun notarytool submit", result.stdout)
        self.assertIn("--keychain-profile formularly-notary --wait", result.stdout)
        self.assertIn("+ xcrun stapler staple", result.stdout)
        self.assertIn("+ xcrun stapler validate", result.stdout)

    def test_api_key_dry_run_dmg(self):
        result = self.notarize("--dry-run", "--key", str(self.key), "--key-id", "KEYID", "--issuer", "ISSUER", str(self.dmg))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("ditto -c", result.stdout)
        self.assertIn(f"+ xcrun notarytool submit {self.dmg}", result.stdout)
        self.assertIn(f"--key {self.key} --key-id KEYID --issuer ISSUER --wait", result.stdout)
        self.assertIn(f"+ xcrun stapler staple {self.dmg}", result.stdout)

    def test_zip_skips_stapling(self):
        result = self.notarize("--dry-run", "--profile", "profile", str(self.zip))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"+ xcrun notarytool submit {self.zip}", result.stdout)
        self.assertIn("zip archives cannot be stapled", result.stderr)
        self.assertNotIn("stapler staple", result.stdout)

    def test_no_staple_flag(self):
        result = self.notarize("--dry-run", "--profile", "profile", "--no-staple", str(self.app))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("notarytool submit", result.stdout)
        self.assertNotIn("stapler staple", result.stdout)

    def test_credentials_and_errors(self):
        env = self.env.copy()
        for key in ("FORMULARLY_NOTARY_PROFILE", "FORMULARLY_NOTARY_KEY_PATH", "FORMULARLY_NOTARY_KEY_ID", "FORMULARLY_NOTARY_ISSUER"):
            env.pop(key, None)
        result = self.notarize(str(self.app), env=env)
        self.assertEqual(result.returncode, 2)
        self.assertIn("FORMULARLY_NOTARY_PROFILE", result.stderr)

        result = self.notarize("--key", str(self.root / "missing.p8"), "--key-id", "K", "--issuer", "I", str(self.app))
        self.assertEqual(result.returncode, 1)
        self.assertIn("notary key not found", result.stderr)

        result = self.notarize("--profile", "p", str(self.root / "missing.dmg"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("artifact not found", result.stderr)

        text_file = self.root / "notes.txt"
        text_file.write_text("x", encoding="utf-8")
        result = self.notarize("--profile", "p", str(text_file))
        self.assertEqual(result.returncode, 1)
        self.assertIn("expected .app, .dmg, .pkg or .zip", result.stderr)

    def test_environment_credentials(self):
        env = self.env.copy()
        env["FORMULARLY_NOTARY_PROFILE"] = "env-profile"
        result = self.notarize("--dry-run", str(self.app), env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("--keychain-profile env-profile --wait", result.stdout)

        env = self.env.copy()
        env["FORMULARLY_NOTARY_KEY_PATH"] = str(self.key)
        env["FORMULARLY_NOTARY_KEY_ID"] = "ENVKEY"
        env["FORMULARLY_NOTARY_ISSUER"] = "ENVISS"
        result = self.notarize("--dry-run", str(self.dmg), env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"--key {self.key} --key-id ENVKEY --issuer ENVISS --wait", result.stdout)

    def test_actual_submission_with_mocks(self):
        result = self.notarize("--profile", "formularly-notary", str(self.app))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = log_lines(self.log)
        self.assertTrue(lines[0].startswith("ditto -c -k --keepParent "), lines)
        self.assertIn("xcrun notarytool submit", lines[1])
        self.assertIn("--keychain-profile formularly-notary --wait", lines[1])
        self.assertEqual(lines[2], f"xcrun stapler staple {self.app}")
        self.assertEqual(lines[3], f"xcrun stapler validate {self.app}")
        self.assertEqual(list(self.root.glob("formularly-notarize.*")), [])

    def test_failed_submission_does_not_staple(self):
        failing = self.root / "failing-bin"
        failing.mkdir()
        write_executable(
            failing / "xcrun",
            "#!/bin/sh\n"
            f"printf 'xcrun %s\\n' \"$*\" >> {shlex.quote(str(self.log))}\n"
            "case \"$*\" in *notarytool*) exit 1 ;; esac\n"
            "exit 0\n",
        )
        write_executable(
            failing / "ditto",
            "#!/bin/sh\n"
            f"printf 'ditto %s\\n' \"$*\" >> {shlex.quote(str(self.log))}\n"
            "exit 0\n",
        )
        env = self.env.copy()
        env["PATH"] = str(failing) + os.pathsep + env["PATH"]
        result = self.notarize("--profile", "p", str(self.app), env=env)
        self.assertNotEqual(result.returncode, 0)
        lines = log_lines(self.log)
        self.assertTrue(any("notarytool submit" in line for line in lines))
        self.assertFalse(any("stapler" in line for line in lines))


@requires_posix_shell
class StapleVerifyTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.app = make_app(self.root)
        self.dmg = self.root / "Formularly.dmg"
        self.dmg.write_bytes(b"dmg")
        self.pkg = self.root / "Formularly.pkg"
        self.pkg.write_bytes(b"pkg")
        self.bin_dir = self.root / "bin"
        self.log = self.root / "mock.log"
        install_mocks(self.bin_dir, self.log)
        self.env = clean_env({"PATH": str(self.bin_dir) + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin")})

    def test_staple_dry_run(self):
        result = run(["bash", str(MACOS / "staple.sh"), "--dry-run", str(self.app)], env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"+ xcrun stapler staple {self.app}", result.stdout)
        self.assertIn(f"+ xcrun stapler validate {self.app}", result.stdout)
        self.assertIn("[stapled]", result.stdout)
        self.assertEqual(log_lines(self.log), [])

    def test_staple_verify_only(self):
        result = run(["bash", str(MACOS / "staple.sh"), "--verify", "--dry-run", str(self.app)], env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("stapler staple", result.stdout)
        self.assertIn(f"+ xcrun stapler validate {self.app}", result.stdout)
        self.assertIn("[validated]", result.stdout)

    def test_staple_with_mock_tools_and_errors(self):
        result = run(["bash", str(MACOS / "staple.sh"), str(self.app)], env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(log_lines(self.log), [f"xcrun stapler staple {self.app}", f"xcrun stapler validate {self.app}"])

        result = run(["bash", str(MACOS / "staple.sh"), str(self.root / "missing.app")], env=self.env)
        self.assertEqual(result.returncode, 1)
        self.assertIn("artifact not found", result.stderr)

        zipped = self.root / "Formularly.zip"
        zipped.write_bytes(b"zip")
        result = run(["bash", str(MACOS / "staple.sh"), str(zipped)], env=self.env)
        self.assertEqual(result.returncode, 1)
        self.assertIn("expected .app, .dmg or .pkg", result.stderr)

    def test_verify_dry_run_per_artifact(self):
        app_result = run(["bash", str(MACOS / "verify.sh"), "--dry-run", "--stapled", str(self.app)], env=self.env)
        self.assertEqual(app_result.returncode, 0, app_result.stderr)
        self.assertIn("+ codesign --verify --deep --strict --verbose=2", app_result.stdout)
        self.assertIn("+ spctl -a -vvv -t exec", app_result.stdout)
        self.assertIn(f"+ xcrun stapler validate {self.app}", app_result.stdout)

        dmg_result = run(["bash", str(MACOS / "verify.sh"), "--dry-run", str(self.dmg)], env=self.env)
        self.assertEqual(dmg_result.returncode, 0, dmg_result.stderr)
        self.assertIn(f"+ codesign --verify --verbose=2 -- {self.dmg}", dmg_result.stdout)
        self.assertIn("+ spctl -a -vvv -t open --context context:primary-signature", dmg_result.stdout)

        pkg_result = run(["bash", str(MACOS / "verify.sh"), "--dry-run", "--stapled", str(self.pkg)], env=self.env)
        self.assertEqual(pkg_result.returncode, 0, pkg_result.stderr)
        self.assertIn(f"+ pkgutil --check-signature {self.pkg}", pkg_result.stdout)
        self.assertIn(f"+ xcrun stapler validate {self.pkg}", pkg_result.stdout)

        bad = self.root / "notes.txt"
        bad.write_text("x", encoding="utf-8")
        bad_result = run(["bash", str(MACOS / "verify.sh"), "--dry-run", str(bad)], env=self.env)
        self.assertEqual(bad_result.returncode, 1)
        self.assertIn("expected .app, .dmg or .pkg", bad_result.stderr)

    def test_verify_with_mock_tools(self):
        result = run(["bash", str(MACOS / "verify.sh"), "--stapled", str(self.app)], env=self.env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        lines = log_lines(self.log)
        self.assertTrue(lines[0].startswith("codesign --verify --deep --strict --verbose=2"))
        self.assertTrue(lines[1].startswith("spctl -a -vvv -t exec"))
        self.assertEqual(lines[2], f"xcrun stapler validate {self.app}")


@requires_posix_shell
class RegisterTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.app = make_app(self.root)
        self.log = self.root / "lsregister.log"
        self.lsregister = write_executable(
            self.root / "bin" / "lsregister",
            "#!/bin/sh\n" f"printf '%s\\n' \"$*\" >> {shlex.quote(str(self.log))}\n" "exit 0\n",
        )
        self.env = clean_env({"FORMULARLY_LSREGISTER": str(self.lsregister), "HOME": str(self.root)})

    def test_dry_run_register_and_unregister(self):
        result = run(["bash", str(MACOS / "register.sh"), "--dry-run", "--app", str(self.app)], env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"+ {self.lsregister} -f {self.app}", result.stdout)
        self.assertIn("formularly://", result.stdout)
        self.assertIn("com.formularly.equation", result.stdout)
        self.assertIn(".eqe", result.stdout)
        self.assertEqual(log_lines(self.log), [])

        result = run(["bash", str(MACOS / "register.sh"), "--dry-run", "--unregister", "--app", str(self.app)], env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"+ {self.lsregister} -u {self.app}", result.stdout)
        self.assertIn("[unregistered]", result.stdout)

    def test_register_with_mock(self):
        result = run(["bash", str(MACOS / "register.sh"), "--app", str(self.app)], env=self.env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(log_lines(self.log), [f"-f {self.app}"])
        self.assertIn("[registered]", result.stdout)

    def test_missing_plist(self):
        empty = self.root / "Empty.app"
        (empty / "Contents").mkdir(parents=True)
        result = run(["bash", str(MACOS / "register.sh"), "--app", str(empty)], env=self.env)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Info.plist not found", result.stderr)


@requires_posix_shell
class InstallOfficeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.app = make_app(self.root)
        resources = self.app / "Contents" / "Resources" / "office" / "mac"
        (resources / "vba").mkdir(parents=True, exist_ok=True)
        (resources / "powerpoint-mac").mkdir(parents=True, exist_ok=True)
        for rel, text in (
            ("FormularlyWord.applescript", "-- word\n"),
            ("FormularlyPowerPoint.applescript", "-- powerpoint\n"),
            ("FormularlyClipboard.js", "// helper\n"),
            ("vba/Formularly.bas", "Attribute VB_Name = \"Formularly\"\n"),
            ("vba/FormularlyEvents.cls", "VERSION 1.0 CLASS\n"),
            ("powerpoint-mac/FormularlyPowerPoint.bas", "Attribute VB_Name = \"FormularlyPowerPoint\"\n"),
        ):
            (resources / rel).write_text(text, encoding="utf-8")
        self.script = MACOS / "install-office.sh"

    def run_install(self, *args: str) -> subprocess.CompletedProcess:
        return run(["bash", str(self.script), "--app", str(self.app), "--home", str(self.home), *args])

    def test_dry_run_prints_targets_without_writing(self):
        result = self.run_install("--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("com.microsoft.Word", result.stdout)
        self.assertIn("com.microsoft.Powerpoint", result.stdout)
        self.assertIn("Startup.localized/Word", result.stdout)
        self.assertFalse((self.home / "Library").exists())

    def test_installs_scripts_and_vba_sources(self):
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        word = self.home / "Library" / "Application Scripts" / "com.microsoft.Word"
        powerpoint = self.home / "Library" / "Application Scripts" / "com.microsoft.Powerpoint"
        self.assertEqual((word / "FormularlyWord.applescript").read_text(encoding="utf-8"), "-- word\n")
        self.assertEqual((word / "FormularlyClipboard.js").read_text(encoding="utf-8"), "// helper\n")
        self.assertEqual((powerpoint / "FormularlyPowerPoint.applescript").read_text(encoding="utf-8"), "-- powerpoint\n")
        self.assertEqual((powerpoint / "FormularlyClipboard.js").read_text(encoding="utf-8"), "// helper\n")
        support = self.home / "Library" / "Application Support" / "Formularly" / "Office"
        self.assertTrue((support / "Word" / "Formularly.bas").is_file())
        self.assertTrue((support / "PowerPoint" / "FormularlyPowerPoint.bas").is_file())
        self.assertIn("Formularly.dotm", result.stdout)
        self.assertIn("FormularlyPowerPoint.ppam", result.stdout)
        again = self.run_install("--uninstall")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertFalse((word / "FormularlyWord.applescript").exists())
        self.assertFalse((powerpoint / "FormularlyPowerPoint.applescript").exists())
        self.assertFalse(support.exists())


class LauncherSourceTests(unittest.TestCase):
    def test_swift_launcher_source(self):
        source = (MACOS / "launcher" / "Formularly.swift").read_text(encoding="utf-8")
        for needle in (
            "import AppKit",
            "application(_ application: NSApplication, open urls: [URL])",
            "application(_ sender: NSApplication, openFile filename: String)",
            "kInternetEventClass",
            "kAEGetURL",
            "handleGetURL",
            "formularly-open",
            "formularly-bin",
            "FORMULARLY_ROOT",
            "open-file",
            "absoluteString.count <= 4096",
            "isCommand(launchArguments)",
            "execv(binary.path, argv)",
        ):
            self.assertIn(needle, source, needle)
        self.assertEqual(source.count("{"), source.count("}"))
        self.assertEqual(source.count("("), source.count(")"))

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "needs swiftc on macOS")
    def test_swift_launcher_hands_commands_to_the_native_program(self):
        with tempfile.TemporaryDirectory() as folder:
            macos = Path(folder) / "Test.app" / "Contents" / "MacOS"
            macos.mkdir(parents=True)
            (macos.parent / "Resources").mkdir()
            (macos.parent / "Info.plist").write_text(
                '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict>'
                "<key>CFBundleExecutable</key><string>Formularly</string>"
                "<key>CFBundleIdentifier</key><string>org.formularly.launcher-test</string>"
                "<key>CFBundlePackageType</key><string>APPL</string></dict></plist>\n",
                encoding="utf-8",
            )
            stub = macos / "formularly-bin"
            stub.write_text('#!/bin/sh\nprintf "%s\\n" "$FORMULARLY_ROOT" "$@"\nexit 7\n', encoding="utf-8")
            stub.chmod(0o755)
            launcher = macos / "Formularly"
            subprocess.run(
                ["swiftc", "-framework", "AppKit", "-o", str(launcher), str(MACOS / "launcher" / "Formularly.swift")],
                check=True, capture_output=True, timeout=300,
            )
            env = {key: value for key, value in os.environ.items() if key != "FORMULARLY_ROOT"}
            for arguments, expected in (
                (["--version"], ["--version"]),
                (["-psn_0_1", "serve", "--port", "8000"], ["serve", "--port", "8000"]),
                (["-NSTest", "YES", "convert", "a b.docx"], ["convert", "a b.docx"]),
                (["no-such-command"], ["no-such-command"]),
            ):
                result = subprocess.run([str(launcher), *arguments], capture_output=True, text=True, env=env, timeout=60)
                self.assertEqual(result.returncode, 7, result.stderr)
                root, *received = result.stdout.splitlines()
                self.assertTrue(root.endswith("Contents/Resources"), root)
                self.assertEqual(received, expected)

    def test_applescript_handler(self):
        source = (MACOS / "launcher" / "FormularlyURLHandler.applescript").read_text(encoding="utf-8")
        for needle in ("on open location theURL", 'starts with "formularly:"', "on open theFiles", "formularly-open", "open-file"):
            self.assertIn(needle, source, needle)

    def test_build_script_compiles_swift_when_requested(self):
        source = (MACOS / "build_app.sh").read_text(encoding="utf-8")
        self.assertIn("swiftc -O -framework AppKit", source)
        self.assertIn("launcher/Formularly.swift", source)
        self.assertIn("formularly-bin", source)
        self.assertIn("Formularly.command", (MACOS / "README.md").read_text(encoding="utf-8"))

    def test_readme_covers_build_sign_notarize_and_register(self):
        text = (MACOS / "README.md").read_text(encoding="utf-8")
        for needle in (
            "build_app.sh",
            "sign.sh",
            "notarize.sh",
            "staple.sh",
            "verify.sh",
            "register.sh",
            "Formularly.command",
            "FORMULARLY_MACOS_IDENTITY",
            "FORMULARLY_NOTARY_PROFILE",
            "codesign",
            "notarytool",
            "stapler",
            "formularly://",
            ".eqe",
            "universal",
            "arm64",
            "x86_64",
            "Info.plist",
        ):
            self.assertIn(needle, text, needle)


if __name__ == "__main__":
    unittest.main()
