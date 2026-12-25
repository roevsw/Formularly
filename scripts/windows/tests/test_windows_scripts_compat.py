"""Windows PowerShell 5.1 compatibility and static-safety tests for the Windows scripts."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WIN = ROOT / "scripts" / "windows"
CHECKER = WIN / "check-scripts.ps1"
COMMON = WIN / "common.ps1"
INSTALL = WIN / "install.ps1"
UNINSTALL = WIN / "uninstall.ps1"
CHECK_OLE = WIN / "check-ole.ps1"
SCRIPTS = ROOT / "scripts"


def find_pwsh():
    for candidate in (os.environ.get("FORMULARLY_PWSH"), shutil.which("pwsh"), shutil.which("powershell")):
        if candidate and Path(candidate).exists():
            return candidate
    local = Path.home() / ".local" / "bin" / "pwsh"
    if local.exists():
        return str(local)
    return None


PWSH = find_pwsh()


def ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def run_pwsh(args, env=None, cwd=None):
    merged = os.environ.copy()
    merged["FORMULARLY_SOURCE"] = str(ROOT)
    if env:
        merged.update(env)
    return subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", *args],
        cwd=str(cwd or ROOT),
        env=merged,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def run_common(script_body):
    command = ". " + ps_quote(COMMON) + "\n" + script_body
    return run_pwsh(["-Command", command])


def run_checker(*paths, json_mode=True):
    arguments = ["-File", str(CHECKER)]
    for path in paths:
        arguments.append(str(path))
    if json_mode:
        arguments.append("-Json")
    result = run_pwsh(arguments)
    data = None
    if json_mode:
        text = result.stdout.strip()
        if text:
            data = json.loads(text)
            problems = data.get("problems", [])
            if isinstance(problems, dict):
                problems = [problems]
            data["problems"] = problems
    return result, data


def problem_rules(problems):
    return [entry["rule"] for entry in problems]


@unittest.skipUnless(PWSH, "PowerShell is not installed")
class WindowsScriptCompatibilityCheckerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="formularly-script-check-")
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write_script(self, name, text, encoding="utf-8"):
        path = self.dir / name
        path.write_text(text, encoding=encoding)
        return path

    def test_checker_accepts_the_repository_scripts(self):
        result, report = run_checker()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(report["ok"])
        self.assertEqual(report["problems"], [])
        self.assertEqual(report["filesChecked"], len(report["files"]))
        expected = sorted(
            str(path.relative_to(ROOT)).replace("\\", "/")
            for path in SCRIPTS.rglob("*.ps1")
        )
        actual = sorted(item.replace("\\", "/") for item in report["files"])
        self.assertEqual(actual, expected)
        self.assertIn("scripts/windows/check-scripts.ps1", actual)
        for required in (
            "scripts/windows/common.ps1",
            "scripts/windows/install.ps1",
            "scripts/windows/uninstall.ps1",
            "scripts/windows/verify.ps1",
            "scripts/windows/check-ole.ps1",
        ):
            self.assertIn(required, actual)

    def test_checker_accepts_a_directory_argument(self):
        result, report = run_checker(WIN)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(report["ok"])
        self.assertTrue(report["files"])
        for item in report["files"]:
            self.assertTrue(item.replace("\\", "/").startswith("scripts/windows/"), item)

    def test_checker_reports_parse_errors(self):
        script = self.write_script("broken.ps1", "#requires -Version 5.1\nif (\n")
        result, report = run_checker(script)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(report["ok"])
        self.assertIn("parse", problem_rules(report["problems"]))
        self.assertTrue(report["problems"][0]["file"].endswith("broken.ps1"))

    def test_checker_rejects_powershell7_syntax(self):
        script = self.write_script(
            "seven.ps1",
            "#requires -Version 5.1\n"
            "$a = 1 ? 'yes' : 'no'\n"
            "$b = $null ?? 'fallback'\n"
            "1 | ForEach-Object -Parallel { $_ }\n",
        )
        result, report = run_checker(script)
        self.assertNotEqual(result.returncode, 0)
        rules = problem_rules(report["problems"])
        self.assertIn("syntax-5.1", rules)
        self.assertIn("command-5.1", rules)
        # Windows PowerShell 5.1 reports these lines as generic parse errors;
        # the checker classifies them as syntax-5.1 so the rules match
        # PowerShell 7 and Linux.
        self.assertNotIn("parse", rules)
        self.assertTrue(any("ForEach-Object" in item["message"] or "Parallel" in item["message"] for item in report["problems"]))

    def test_checker_rejects_powershell7_commands_and_parameters(self):
        script = self.write_script(
            "params.ps1",
            "#requires -Version 5.1\n"
            "$j = '{}' | ConvertFrom-Json -AsHashtable\n"
            "$p = Join-Path 'a' 'b' -AdditionalChildPath 'c'\n"
            "Set-ItemProperty -LiteralPath 'HKCU:\\Software\\FormularlyCheck' -Name 'X' -Value 1 -Type DWord\n"
            "Get-Content -LiteralPath 'file.txt' -Encoding utf8NoBOM\n",
        )
        result, report = run_checker(script)
        self.assertNotEqual(result.returncode, 0)
        messages = "\n".join(item["message"] for item in report["problems"])
        for needle in ("AsHashtable", "AdditionalChildPath", "Type", "utf8NoBOM"):
            self.assertIn(needle, messages)
        self.assertTrue(all(item["rule"] in ("command-5.1", "unsafe-registry") for item in report["problems"]))

    def test_checker_rejects_dotnet_apis_missing_from_framework_4_8(self):
        script = self.write_script(
            "apis.ps1",
            "#requires -Version 5.1\n"
            "$a = [System.IO.Path]::GetRelativePath('a', 'b')\n"
            "$b = [System.IO.Path]::Join('a', 'b')\n"
            "$c = [System.Environment]::ProcessPath\n"
            "$d = [System.String]::Contains('abc', 'a')\n"
            "$e = [System.Random]::Shared\n"
            "$f = [System.Math]::Clamp(1, 0, 2)\n"
            "$g = New-Object System.Diagnostics.ProcessStartInfo\n"
            "$g.ArgumentList = @('x')\n",
        )
        result, report = run_checker(script)
        self.assertNotEqual(result.returncode, 0)
        dotnet = [item for item in report["problems"] if item["rule"] == "dotnet-api"]
        self.assertGreaterEqual(len(dotnet), 7)

    def test_checker_rejects_powershell6_automatic_variables(self):
        script = self.write_script(
            "vars.ps1",
            "#requires -Version 5.1\n"
            "if ($IsWindows) { Write-Output 'windows' }\n"
            "if ($PSStyle) { Write-Output 'style' }\n",
        )
        result, report = run_checker(script)
        self.assertNotEqual(result.returncode, 0)
        rules = problem_rules(report["problems"])
        self.assertEqual(rules.count("automatic-variable"), 2)

    def test_checker_rejects_missing_requires_header(self):
        script = self.write_script("no-header.ps1", "Write-Output 'hello'\n")
        result, report = run_checker(script)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(problem_rules(report["problems"]), ["requires"])

    def test_checker_requires_bom_for_non_ascii_scripts(self):
        body = "#requires -Version 5.1\n# caf\u00e9\nWrite-Output 'ok'\n".encode("utf-8")
        plain = self.dir / "plain.ps1"
        plain.write_bytes(body)
        result, report = run_checker(plain)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(problem_rules(report["problems"]), ["encoding"])
        bom = self.dir / "bom.ps1"
        bom.write_bytes(b"\xef\xbb\xbf" + body)
        result, report = run_checker(bom)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(report["problems"], [])

    def test_checker_rejects_write_error_in_catch_unless_continue(self):
        bad = self.write_script(
            "catch-bad.ps1",
            "#requires -Version 5.1\n"
            "try { throw 'boom' } catch { Write-Error 'bad'; exit 1 }\n",
        )
        result, report = run_checker(bad)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("catch-error", problem_rules(report["problems"]))
        good = self.write_script(
            "catch-good.ps1",
            "#requires -Version 5.1\n"
            "try { throw 'boom' } catch { Write-Error 'bad' -ErrorAction Continue; exit 1 }\n"
            "try { throw 'boom' } catch { [Console]::Error.WriteLine('error: ' + $_.Exception.Message); exit 1 }\n",
        )
        result, report = run_checker(good)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(report["problems"], [])

    def test_checker_rejects_unsafe_removal_and_literal_registry_paths(self):
        marker = self.dir / "keep-marker.txt"
        marker.write_text("keep", encoding="utf-8")
        script = self.write_script(
            "unsafe.ps1",
            "#requires -Version 5.1\n"
            "Remove-Item -Path $target -Recurse -Force\n"
            "Remove-Item -LiteralPath '/' -Recurse -Force\n"
            "Remove-Item -LiteralPath 'C:\\*' -Recurse -Force\n"
            "New-Item -Path 'HKLM:\\Software\\FormularlyCheck' -Force | Out-Null\n"
            "Invoke-Expression 'Write-Output x'\n"
            "Start-Process -FilePath 'formularly.exe' -Verb RunAs\n",
        )
        result, report = run_checker(script)
        self.assertNotEqual(result.returncode, 0)
        rules = problem_rules(report["problems"])
        self.assertGreaterEqual(rules.count("unsafe-remove"), 3)
        self.assertIn("unsafe-registry", rules)
        self.assertGreaterEqual(rules.count("unsafe-command"), 2)
        self.assertTrue(marker.exists(), "the checker must parse scripts, never run them")

    def test_checker_rejects_removal_without_literal_path(self):
        script = self.write_script(
            "positional.ps1",
            "#requires -Version 5.1\nRemove-Item $target -Recurse -Force\n",
        )
        result, report = run_checker(script)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unsafe-remove", problem_rules(report["problems"]))

    def test_checker_reports_json_shape(self):
        result, report = run_checker(json_mode=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIsInstance(report, dict)
        self.assertIn("ok", report)
        self.assertIn("filesChecked", report)
        self.assertIn("files", report)
        self.assertIn("problems", report)
        self.assertIsInstance(report["problems"], list)

    def test_checker_text_output_is_clean_for_the_repository(self):
        result, _ = run_checker(json_mode=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("0 problem(s)", result.stdout)


@unittest.skipUnless(PWSH, "PowerShell is not installed")
class WindowsScriptRuntimeHelperTests(unittest.TestCase):
    def test_process_helper_captures_stdout_stderr_and_exit_code(self):
        code = "import sys; print('out line'); print('err line', file=sys.stderr); sys.exit(7)"
        body = "\n".join([
            "$ErrorActionPreference = 'Stop'",
            "$r = Invoke-FormularlyProcess -FilePath " + ps_quote(sys.executable)
            + " -ArgumentList @('-c', " + ps_quote(code) + ")",
            "@{ code = $r.ExitCode; out = $r.StdOut.Trim(); err = $r.StdErr.Trim() } | ConvertTo-Json -Compress",
        ])
        result = run_common(body)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["code"], 7)
        self.assertEqual(data["out"], "out line")
        self.assertEqual(data["err"], "err line")

    def test_process_helper_does_not_throw_on_nonzero_exit_under_stop(self):
        code = "import sys; print('warn', file=sys.stderr); sys.exit(3)"
        body = "\n".join([
            "$ErrorActionPreference = 'Stop'",
            "$r = Invoke-FormularlyProcess -FilePath " + ps_quote(sys.executable)
            + " -ArgumentList @('-c', " + ps_quote(code) + ")",
            "Write-Output ('code=' + $r.ExitCode)",
        ])
        result = run_common(body)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("code=3", result.stdout)

    def test_quoted_argument_helper_matches_windows_rules(self):
        body = "\n".join([
            "$items = [ordered]@{",
            "  plain = (ConvertTo-FormularlyQuotedArgument -Value 'plain')",
            "  spaced = (ConvertTo-FormularlyQuotedArgument -Value 'two words')",
            "  quote = (ConvertTo-FormularlyQuotedArgument -Value 'a\"b')",
            "  empty = (ConvertTo-FormularlyQuotedArgument -Value '')",
            "  trailing = (ConvertTo-FormularlyQuotedArgument -Value 'C:\\dir with space\\')",
            "}",
            "$items | ConvertTo-Json -Compress",
        ])
        result = run_common(body)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["plain"], "plain")
        self.assertEqual(data["spaced"], '"two words"')
        self.assertEqual(data["quote"], '"a\\"b"')
        self.assertEqual(data["empty"], '""')
        self.assertEqual(data["trailing"], '"C:\\dir with space\\\\"')

    def test_install_error_goes_to_stderr_as_plain_text(self):
        with tempfile.TemporaryDirectory(prefix="formularly-compat-test-") as tmp:
            directory = Path(tmp)
            binary = directory / "missing.exe"
            target = directory / "installed" / "Formularly"
            result = run_pwsh([
                "-File", str(INSTALL),
                "-SourceDir", str(ROOT),
                "-Binary", str(binary),
                "-InstallDir", str(target),
                "-DryRun",
            ])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("error:", result.stderr.lower())
            self.assertIn("not found", result.stderr.lower())
            self.assertNotIn("\x1b[", result.stderr)
            self.assertEqual(result.stdout.strip(), "")

    def test_uninstall_refusal_goes_to_stderr_as_plain_text(self):
        with tempfile.TemporaryDirectory(prefix="formularly-compat-test-") as tmp:
            plain = Path(tmp) / "not-formularly"
            plain.mkdir()
            marker = plain / "keep.txt"
            marker.write_text("keep", encoding="utf-8")
            result = run_pwsh(["-File", str(UNINSTALL), "-InstallDir", str(plain), "-Quiet"])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("error:", result.stderr.lower())
            self.assertIn("refusing", result.stderr.lower())
            self.assertNotIn("\x1b[", result.stderr)
            self.assertTrue(marker.exists())
            self.assertTrue(plain.exists())

    def test_install_plan_copies_the_com_probe_and_script_checker(self):
        with tempfile.TemporaryDirectory(prefix="formularly-compat-test-") as tmp:
            directory = Path(tmp)
            binary = directory / "formularly.exe"
            binary.write_bytes(b"MZ fake executable")
            target = directory / "installed" / "Formularly"
            result = run_pwsh([
                "-File", str(INSTALL),
                "-SourceDir", str(ROOT),
                "-Binary", str(binary),
                "-InstallDir", str(target),
                "-DryRun",
            ])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            plan = json.loads(result.stdout)
            targets = {entry["To"].replace("\\", "/") for entry in plan["files"]}
            self.assertIn(str(target / "scripts" / "windows" / "check-ole.ps1").replace("\\", "/"), targets)
            self.assertIn(str(target / "scripts" / "windows" / "check-scripts.ps1").replace("\\", "/"), targets)

    def test_verify_uses_process_helper_outputs(self):
        core = (ROOT / "native" / "crates" / "formularly-core" / "src" / "lib.rs").read_text(encoding="utf-8")
        match = re.search(r'PRODUCT_VERSION\s*:\s*&str\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+)"', core)
        self.assertIsNotNone(match)
        version = match.group(1)
        with tempfile.TemporaryDirectory(prefix="formularly-compat-test-") as tmp:
            directory = Path(tmp)
            if os.name == "nt":
                # A .cmd stand-in is runnable on Windows through the process
                # helper's cmd.exe branch; a POSIX shell script is not.
                fake = directory / "formularly.cmd"
                fake.write_text(
                    "@echo off\r\n"
                    "if \"%~1\"==\"--version\" (\r\n"
                    f"  echo Formularly {version}\r\n"
                    "  exit /b 0\r\n"
                    ")\r\n"
                    "if \"%~1\"==\"selftest\" (\r\n"
                    "  echo 19/19 checks passed\r\n"
                    "  exit /b 0\r\n"
                    ")\r\n"
                    "exit /b 2\r\n",
                    encoding="utf-8",
                )
            else:
                fake = directory / "formularly"
                fake.write_text(
                    "#!/bin/sh\n"
                    f"if [ \"$1\" = \"--version\" ]; then echo 'Formularly {version}'; exit 0; fi\n"
                    "if [ \"$1\" = \"selftest\" ]; then echo '19/19 checks passed'; exit 0; fi\n"
                    "exit 2\n",
                    encoding="utf-8",
                )
                fake.chmod(0o755)
            result = run_pwsh([
                "-File", str(WIN / "verify.ps1"),
                "-InstallDir", str(directory / "install"),
                "-Binary", str(fake),
                "-SkipRegistry",
            ])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            report = json.loads(result.stdout)
            self.assertTrue(report["ok"])
            self.assertEqual(report["version"], f"Formularly {version}")
            self.assertTrue(report["selftestOk"])


@unittest.skipUnless(PWSH, "PowerShell is not installed")
class WindowsScriptStaticContractTests(unittest.TestCase):
    def test_every_script_has_a_51_requires_header(self):
        scripts = sorted(SCRIPTS.rglob("*.ps1"))
        self.assertGreaterEqual(len(scripts), 12)
        for path in scripts:
            text = path.read_text(encoding="utf-8-sig")
            self.assertRegex(
                text,
                r"(?im)^\s*#requires\s+-Version\s+5\.1(?:\s|$)",
                f"{path.relative_to(ROOT)} lacks the version header",
            )
            self.assertTrue(path.read_bytes().isascii() or path.read_bytes().startswith(b"\xef\xbb\xbf"), str(path))

    def test_cmd_wrappers_use_crlf_and_are_ascii(self):
        wrappers = sorted(WIN.glob("*.cmd")) + [ROOT / "formularly.cmd"]
        self.assertGreaterEqual(len(wrappers), 5)
        for path in wrappers:
            data = path.read_bytes()
            self.assertNotIn(b"\n", data.replace(b"\r\n", b""), f"{path.name} has LF-only line endings")
            self.assertTrue(data.isascii(), f"{path.name} is not ASCII")
            text = data.decode("ascii")
            self.assertIn("@echo off", text)
            self.assertIn("setlocal", text)
            self.assertIn("exit /b", text)

    def test_powershell_cmd_wrappers_are_quoted_and_preserve_the_exit_code(self):
        wrappers = sorted(WIN.glob("*.cmd"))
        self.assertGreaterEqual(len(wrappers), 4)
        for path in wrappers:
            text = path.read_text(encoding="ascii")
            self.assertIn("-NoProfile", text)
            self.assertIn("-ExecutionPolicy Bypass", text)
            self.assertIn('"%~dp0', text)
            self.assertIn("%*", text)
            self.assertIn("exit /b %ERRORLEVEL%", text)

    def test_check_ole_uses_explicit_registry_view_values(self):
        text = CHECK_OLE.read_text(encoding="utf-8")
        self.assertNotIn("RegistryView]::$View", text)
        self.assertIn("[Microsoft.Win32.RegistryView]::Registry64", text)
        self.assertIn("[Microsoft.Win32.RegistryView]::Registry32", text)

    def test_common_does_not_use_process_start_info_argument_list(self):
        text = COMMON.read_text(encoding="utf-8")
        self.assertNotIn(".ArgumentList", text)
        self.assertIn("Invoke-FormularlyProcess", text)
        self.assertIn("ConvertTo-FormularlyQuotedArgument", text)

    def test_installer_scripts_document_the_checker(self):
        readme = (WIN / "README.md").read_text(encoding="utf-8")
        self.assertIn("check-scripts.ps1", readme)
        self.assertIn("#requires -Version 5.1", readme)


if __name__ == "__main__":
    unittest.main()
