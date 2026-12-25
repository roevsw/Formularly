"""Tests for the native Windows installer scripts (PowerShell)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WIN = ROOT / "scripts" / "windows"
INSTALL = WIN / "install.ps1"
UNINSTALL = WIN / "uninstall.ps1"
VERIFY = WIN / "verify.ps1"
COMMON = WIN / "common.ps1"
CHECK_OLE = WIN / "check-ole.ps1"
CHECK_WORD = WIN / "check-word.ps1"
CHECK_SCRIPTS = WIN / "check-scripts.ps1"
BUILD_MSI = WIN / "build_msi.py"
BUILD_INSTALLER = WIN / "build_installer.ps1"
SIGN_INSTALLER = WIN / "sign_installer.ps1"
if str(WIN) not in sys.path:
    sys.path.insert(0, str(WIN))
import build_msi  # noqa: E402
import msi_format  # noqa: E402

CLSID = "{14209B92-0A1B-571E-AF61-84383679BB38}"
USER_CLASSES = r"HKCU:\Software\Classes"
MACHINE_CLASSES = r"HKLM:\Software\Classes"

# Registry keys that hold other programs' data or are hives. None of these may
# ever appear in a removal list or as a write target.
SHARED_PARENTS = {
    r"HKCU:",
    r"HKCU:\Software",
    r"HKCU:\Software\Microsoft",
    r"HKCU:\Software\Microsoft\Windows",
    r"HKCU:\Software\Microsoft\Windows\CurrentVersion",
    r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall",
    r"HKCU:\Software\Classes",
    r"HKCU:\Software\Classes\CLSID",
    r"HKCU:\Software\Classes\WOW6432Node",
    r"HKCU:\Software\Classes\WOW6432Node\CLSID",
    r"HKLM:",
    r"HKLM:\Software",
    r"HKLM:\Software\Microsoft",
    r"HKLM:\Software\Microsoft\Windows",
    r"HKLM:\Software\Microsoft\Windows\CurrentVersion",
    r"HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall",
    r"HKLM:\Software\Classes",
    r"HKLM:\Software\Classes\CLSID",
    r"HKLM:\Software\Classes\WOW6432Node",
    r"HKLM:\Software\Classes\WOW6432Node\CLSID",
}

OWNED_NAMES = ("Formularly.Equation", CLSID, ".eqe", "formularly", "Formularly")

ALLOWED_USER_ROOTS = [
    USER_CLASSES + r"\Formularly.Equation",
    USER_CLASSES + r"\CLSID" + "\\" + CLSID,
    USER_CLASSES + r"\WOW6432Node\Formularly.Equation",
    USER_CLASSES + r"\WOW6432Node\CLSID" + "\\" + CLSID,
    USER_CLASSES + r"\.eqe",
    USER_CLASSES + r"\formularly",
    r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Formularly",
]

ALLOWED_MACHINE_ROOTS = [
    MACHINE_CLASSES + r"\Formularly.Equation",
    MACHINE_CLASSES + r"\CLSID" + "\\" + CLSID,
    MACHINE_CLASSES + r"\WOW6432Node\Formularly.Equation",
    MACHINE_CLASSES + r"\WOW6432Node\CLSID" + "\\" + CLSID,
    MACHINE_CLASSES + r"\.eqe",
    MACHINE_CLASSES + r"\formularly",
    r"HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Formularly",
]


def find_pwsh():
    for candidate in (os.environ.get("FORMULARLY_PWSH"), shutil.which("pwsh"), shutil.which("powershell")):
        if candidate and Path(candidate).exists():
            return candidate
    local = Path.home() / ".local" / "bin" / "pwsh"
    if local.exists():
        return str(local)
    return None


PWSH = find_pwsh()


def expected_version():
    return "0.4.1.0"


def pe_executable(machine=0x8664, subsystem=2, marker=b"formularly executable fixture", magic=0x20B):
    """Build a minimal Windows PE image for executable validation tests."""
    dos = bytearray(0x40)
    dos[0:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 0x40)
    coff = struct.pack("<4sHHIIIHH", b"PE\x00\x00", machine, 1, 0, 0, 0, 0xF0, 0x0022)
    optional = bytearray(0xF0)
    struct.pack_into("<H", optional, 0, magic)
    struct.pack_into("<H", optional, 68, subsystem)
    section = bytearray(40)
    section[0:5] = b".text"
    return bytes(dos) + coff + bytes(optional) + bytes(section) + marker


def expand_installdir(value, folder):
    """Expand [INSTALLDIR] the way Windows Installer does: the resolved folder
    always ends with a backslash."""
    return value.replace("[INSTALLDIR]", folder.rstrip("\\/") + "\\")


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
    """Run a PowerShell snippet with common.ps1 dot-sourced."""
    command = ". " + ps_quote(COMMON) + "\n" + script_body
    return run_pwsh(["-Command", command])


def common_json(expression):
    result = run_common("(" + expression + ") | ConvertTo-Json -Depth 8 -Compress")
    if result.returncode != 0:
        raise AssertionError(f"PowerShell failed: {result.stdout}\n{result.stderr}")
    return json.loads(result.stdout)


def plan_for(target, binary, *extra, install=INSTALL):
    return run_pwsh([
        "-File", str(install),
        "-SourceDir", str(ROOT),
        "-Binary", str(binary),
        "-InstallDir", str(target),
        "-DryRun",
        *extra,
    ])


def registry_entries(exe, scope="User"):
    expression = "@(Get-FormularlyRegistryEntries -ExePath " + ps_quote(str(exe)) + " -Scope " + scope + ")"
    return common_json(expression)


def write_snapshot(path: Path, entries) -> Path:
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


def make_fake_install(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "formularly.exe").write_bytes(b"MZ fake executable")
    scripts = folder / "scripts" / "windows"
    scripts.mkdir(parents=True, exist_ok=True)
    (scripts / "uninstall.ps1").write_text("# stand-in\n", encoding="utf-8")
    return folder


def write_standin(directory: Path, name: str, version: str, fail: bool = False) -> Path:
    """Create a runnable stand-in program for the current operating system."""
    if os.name == "nt":
        path = directory / (name + ".cmd")
        if fail:
            body = "@echo off\r\nexit /b 3\r\n"
        else:
            body = (
                "@echo off\r\n"
                "if \"%1\"==\"--version\" (\r\n"
                f"  echo Formularly {version}\r\n"
                "  exit /b 0\r\n"
                ")\r\n"
                "if \"%1\"==\"selftest\" (\r\n"
                "  echo 19/19 checks passed\r\n"
                "  exit /b 0\r\n"
                ")\r\n"
                "exit /b 2\r\n"
            )
        path.write_text(body, encoding="utf-8")
        return path
    path = directory / name
    if fail:
        body = "#!/bin/sh\nexit 3\n"
    else:
        body = (
            "#!/bin/sh\n"
            f"if [ \"$1\" = \"--version\" ]; then echo 'Formularly {version}'; exit 0; fi\n"
            "if [ \"$1\" = \"selftest\" ]; then echo '19/19 checks passed'; exit 0; fi\n"
            "exit 2\n"
        )
    path.write_text(body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def is_elevated_windows() -> bool:
    if os.name != "nt":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


@unittest.skipUnless(PWSH, "PowerShell is not installed")
class WindowsInstallerPlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="formularly-win-test-")
        self.dir = Path(self.tmp.name)
        self.binary = self.dir / "formularly.exe"
        self.binary.write_bytes(b"MZ fake executable")
        self.target = self.dir / "installed" / "Formularly"

    def tearDown(self):
        self.tmp.cleanup()

    def test_dry_run_prints_plan_and_changes_nothing(self):
        result = plan_for(self.target, self.binary)
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertTrue(plan["dryRun"])
        self.assertEqual(plan["product"], "Formularly")
        self.assertEqual(plan["version"], expected_version())
        self.assertEqual(plan["scope"], "user")
        self.assertFalse(plan["machineWide"])
        self.assertFalse(plan["requiresElevation"])
        self.assertEqual(plan["installDir"], str(self.target))
        self.assertEqual(plan["executable"], str(self.target / "formularly.exe"))
        self.assertFalse(self.target.exists(), "dry run must not create the install folder")
        self.assertFalse(self.target.parent.exists(), "dry run must not create folders")
        self.assertEqual(len(plan["actions"]), 4)

    def test_dry_run_plan_file_is_the_only_file_written(self):
        plan_file = self.dir / "plan.json"
        result = plan_for(self.target, self.binary, "-PlanFile", str(plan_file))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(plan_file.is_file())
        plan = json.loads(plan_file.read_text(encoding="utf-8"))
        self.assertEqual(plan["version"], expected_version())
        self.assertEqual(plan["scope"], "user")
        self.assertFalse(self.target.exists())

    def test_dry_run_requires_existing_binary(self):
        missing = self.dir / "missing.exe"
        result = plan_for(self.target, missing)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not found", (result.stderr + result.stdout).lower())

    def test_plan_copies_binary_and_application_folders(self):
        plan = json.loads(plan_for(self.target, self.binary).stdout)
        targets = {entry["To"] for entry in plan["files"]}
        self.assertIn(str(self.target / "formularly.exe"), targets)
        for name in ("app", "data", "office", "examples"):
            self.assertIn(str(self.target / name), targets)
        self.assertIn(str(self.target / "LICENSE"), targets)
        self.assertIn(str(self.target / "README.md"), targets)
        self.assertIn(str(self.target / "THIRD_PARTY_NOTICES.md"), targets)
        self.assertIn(str(self.target / "scripts" / "windows" / "uninstall.ps1"), targets)

    def test_registry_entries_are_subkeys_with_default_values(self):
        plan = json.loads(plan_for(self.target, self.binary).stdout)
        entries = plan["registry"]
        self.assertGreaterEqual(len(entries), 18)
        for entry in entries:
            if entry["Key"].rstrip("\\").endswith("\\formularly") and entry["Name"] == "URL Protocol":
                continue
            self.assertEqual(entry["Name"], "", f"COM values must be default values: {entry}")
        by_key = {entry["Key"].rstrip("\\"): entry["Value"] for entry in entries}
        exe = str(self.target / "formularly.exe")
        base = USER_CLASSES
        self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\LocalServer32"], f'"{exe}"')
        self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\ProgID"], "Formularly.Equation")
        self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\VersionIndependentProgID"], "Formularly.Equation")
        self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\InProcHandler32"], "ole32.dll")
        self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\Verb\\0"], "&Open,0,2")
        self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\Verb\\1"], "&Edit,0,2")
        self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\AuxUserType\\2"], "Equation")
        self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\MiscStatus"], "0")
        self.assertEqual(by_key[f"{base}\\Formularly.Equation\\CLSID"], CLSID)
        self.assertEqual(by_key[f"{base}\\Formularly.Equation"], "Formularly Equation")
        self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}"], "Formularly Equation")
        self.assertEqual(by_key[f"{base}\\.eqe"], "Formularly.Equation")
        self.assertEqual(by_key[f"{base}\\formularly\\shell\\open\\command"], f'"{exe}" "%1"')
        for index in range(6):
            self.assertIn(f"{base}\\CLSID\\{CLSID}\\DataFormats\\GetSet\\{index}", by_key)
        wow = base + r"\WOW6432Node"
        self.assertEqual(by_key[f"{wow}\\CLSID\\{CLSID}\\LocalServer32"], f'"{exe}"')
        self.assertEqual(by_key[f"{wow}\\CLSID\\{CLSID}\\ProgID"], "Formularly.Equation")
        self.assertEqual(by_key[f"{wow}\\CLSID\\{CLSID}\\InProcHandler32"], "ole32.dll")
        self.assertEqual(by_key[f"{wow}\\Formularly.Equation"], "Formularly Equation")
        self.assertEqual(by_key[f"{wow}\\Formularly.Equation\\CLSID"], CLSID)
        self.assertTrue(any(e["Key"].endswith("\\Formularly.Equation") for e in entries))
        self.assertFalse(any(k.startswith("HKLM:") for k in by_key), "the per-user plan writes only HKCU")

    def test_plan_creates_shortcuts(self):
        plan = json.loads(plan_for(self.target, self.binary).stdout)
        locations = {item["Location"] for item in plan["shortcuts"]}
        self.assertEqual(locations, {"desktop", "start-menu"})

    def test_plan_can_skip_shortcuts_association_and_protocol(self):
        plan = json.loads(plan_for(
            self.target, self.binary, "-NoShortcuts", "-NoAssociations", "-NoProtocol",
        ).stdout)
        self.assertEqual(plan["shortcuts"], [])
        keys = [e["Key"] for e in plan["registry"]]
        self.assertFalse(any(k.endswith("\\.eqe") for k in keys))
        self.assertFalse(any("\\formularly\\" in k or k.endswith("\\formularly") for k in keys))
        self.assertTrue(any(k.endswith("\\LocalServer32") for k in keys))

    def test_dry_run_never_starts_a_process_or_creates_a_venv(self):
        plan = json.loads(plan_for(self.target, self.binary).stdout)
        text = json.dumps(plan).lower()
        for forbidden in ("venv", "pip ", "pyinstaller", "formularly_launch"):
            self.assertNotIn(forbidden, text)
        self.assertFalse(any(self.dir.glob("**/.venv")))

    # -- registry root safety ------------------------------------------------

    def test_registry_roots_are_exact_formularly_keys(self):
        user_roots = common_json("@(Get-FormularlyRegistryRoots -Scope User)")
        machine_roots = common_json("@(Get-FormularlyRegistryRoots -Scope Machine)")
        self.assertEqual(user_roots, ALLOWED_USER_ROOTS)
        self.assertEqual(machine_roots, ALLOWED_MACHINE_ROOTS)
        for scope, roots in (("user", user_roots), ("machine", machine_roots)):
            self.assertEqual(len(roots), len(set(roots)), f"duplicate {scope} roots")
            for root in roots:
                self.assertRegex(root, r"^(HKCU|HKLM):\\", f"{scope} root keeps its full hive path: {root}")
                self.assertNotIn(root, SHARED_PARENTS, f"{scope} root is a shared parent: {root}")
                self.assertTrue(
                    any(root.endswith("\\" + name) for name in OWNED_NAMES),
                    f"{scope} root is not a Formularly-owned name: {root}",
                )
                self.assertFalse(root.startswith("\\"), f"{scope} root lost its hive: {root}")

    def test_no_registry_root_is_a_shared_parent_or_prefix_of_one(self):
        roots = common_json("@(Get-FormularlyRegistryRoots -Scope User)") + common_json(
            "@(Get-FormularlyRegistryRoots -Scope Machine)"
        )
        for root in roots:
            self.assertNotEqual(root.rstrip("\\"), USER_CLASSES)
            self.assertNotEqual(root.rstrip("\\"), r"HKCU:\Software")
            self.assertNotIn(root, SHARED_PARENTS)
            for other in roots:
                if other == root:
                    continue
                self.assertFalse(other.startswith(root + "\\"), f"{root} is a parent of {other}")
        # The two split fragments produced by the old comma/plus expression must not exist.
        self.assertNotIn("\\.eqe", roots)
        self.assertNotIn("\\formularly", roots)

    def test_remove_refuses_shared_parents_and_foreign_keys(self):
        bad_roots = sorted(SHARED_PARENTS) + [
            r"HKCU:\Software\Classes\Other.Application",
            r"HKLM:\Software\Classes\Other.Application",
            r"HKCU:\Software\Classes\Formularly.Equation\*",
            r"HKCU:\Software\Classes\Formularly.Equation\..\Classes",
            r"HKCU:\Software\Classes\Formularly.Equation.1",
            "",
        ]
        script = "\n".join([
            "$bad = @(" + ", ".join(ps_quote(root) for root in bad_roots) + ")",
            "foreach ($root in $bad) {",
            "  try {",
            "    [void](Remove-FormularlyRegistryRoots -Roots @($root) -ValidateOnly)",
            "    Write-Output ('ACCEPTED:' + $root)",
            "    exit 1",
            "  } catch {",
            "    if ($_.Exception.Message -notmatch 'Refusing') {",
            "      Write-Output ('WRONG-ERROR:' + $root + ':' + $_.Exception.Message)",
            "      exit 2",
            "    }",
            "  }",
            "}",
            "Write-Output 'refused-all'",
        ])
        result = run_common(script)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("refused-all", result.stdout)

    def test_remove_accepts_only_the_exact_formularly_roots(self):
        script = "\n".join([
            "$allowed = @(Get-FormularlyRegistryRoots -Scope User) + @(Get-FormularlyRegistryRoots -Scope Machine)",
            "$validated = @(Remove-FormularlyRegistryRoots -Roots $allowed -ValidateOnly)",
            "if ($validated.Count -ne $allowed.Count) { Write-Output 'count-mismatch'; exit 1 }",
            "Write-Output ('validated:' + $validated.Count)",
        ])
        result = run_common(script)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"validated:{len(ALLOWED_USER_ROOTS) + len(ALLOWED_MACHINE_ROOTS)}", result.stdout)
        scoped = run_common(
            "\n".join([
                "$machine = @(Get-FormularlyRegistryRoots -Scope Machine)",
                "foreach ($root in $machine) {",
                "  try {",
                "    [void](Remove-FormularlyRegistryRoots -Roots @($root) -Scope User -ValidateOnly)",
                "    Write-Output ('ACCEPTED:' + $root)",
                "    exit 1",
                "  } catch { }",
                "}",
                "$user = @(Get-FormularlyRegistryRoots -Scope User)",
                "foreach ($root in $user) {",
                "  try {",
                "    [void](Remove-FormularlyRegistryRoots -Roots @($root) -Scope Machine -ValidateOnly)",
                "    Write-Output ('ACCEPTED:' + $root)",
                "    exit 1",
                "  } catch { }",
                "}",
                "Write-Output 'scope-restricted'",
            ])
        )
        self.assertEqual(scoped.returncode, 0, scoped.stdout + scoped.stderr)
        self.assertIn("scope-restricted", scoped.stdout)

    def test_write_refuses_keys_outside_formularly_roots(self):
        bad_keys = [
            USER_CLASSES,
            r"HKCU:\Software",
            r"HKCU:\Software\Classes\CLSID",
            r"HKCU:\Software\Classes\Other.Application",
            r"HKLM:\Software\Classes",
            r"HKLM:\Software\Classes\CLSID",
            r"HKLM:\Software\Classes\Other.Application",
            r"HKCU:\Software\Classes\Formularly.Equation\..\Classes",
        ]
        script = "\n".join([
            "$bad = @(" + ", ".join(ps_quote(key) for key in bad_keys) + ")",
            "foreach ($key in $bad) {",
            "  $refused = $false",
            "  foreach ($scope in @('User', 'Machine')) {",
            "    try { [void](Assert-FormularlyRegistryWriteKey -Key $key -Scope $scope) } catch { $refused = $true }",
            "    if (-not $refused) { Write-Output ('ACCEPTED:' + $scope + ':' + $key); exit 1 }",
            "  }",
            "}",
            "Write-Output 'refused-all-writes'",
        ])
        result = run_common(script)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("refused-all-writes", result.stdout)

    def test_plan_never_contains_shared_parent_or_foreign_registry_keys(self):
        for extra in ((), ("-MachineWide",), ("-NoAssociations", "-NoProtocol")):
            plan = json.loads(plan_for(self.target, self.binary, *extra).stdout)
            allowed = ALLOWED_MACHINE_ROOTS if "-MachineWide" in extra else ALLOWED_USER_ROOTS
            for root in plan["registryRoots"]:
                self.assertNotIn(root, SHARED_PARENTS)
                self.assertTrue(
                    any(root == item for item in allowed),
                    f"root not in the allow-list: {root}",
                )
            for entry in plan["registry"]:
                key = entry["Key"].rstrip("\\")
                self.assertNotIn(key, SHARED_PARENTS)
                self.assertTrue(
                    any(key == item or key.startswith(item + "\\") for item in allowed),
                    f"registry key outside Formularly-owned roots: {key}",
                )

    # -- machine-wide registration -------------------------------------------

    def test_machine_wide_dry_run_registers_hklm_class_and_wow6432node(self):
        plan = json.loads(plan_for(self.target, self.binary, "-MachineWide").stdout)
        self.assertEqual(plan["scope"], "machine")
        self.assertTrue(plan["machineWide"])
        self.assertTrue(plan["requiresElevation"])
        self.assertEqual(plan["classesRoot"], MACHINE_CLASSES)
        self.assertEqual(plan["uninstallKey"], r"HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Formularly")
        self.assertIn("-MachineWide", plan["uninstallString"])
        by_key = {entry["Key"].rstrip("\\"): entry["Value"] for entry in plan["registry"]}
        exe = str(self.target / "formularly.exe")
        for base in (MACHINE_CLASSES, MACHINE_CLASSES + r"\WOW6432Node"):
            self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\LocalServer32"], f'"{exe}"')
            self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\ProgID"], "Formularly.Equation")
            self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\VersionIndependentProgID"], "Formularly.Equation")
            self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\InProcHandler32"], "ole32.dll")
            self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\Verb\\0"], "&Open,0,2")
            self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\Verb\\1"], "&Edit,0,2")
            self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\AuxUserType\\2"], "Equation")
            self.assertEqual(by_key[f"{base}\\CLSID\\{CLSID}\\MiscStatus"], "0")
            self.assertEqual(by_key[f"{base}\\Formularly.Equation\\CLSID"], CLSID)
        self.assertEqual(by_key[f"{MACHINE_CLASSES}\\.eqe"], "Formularly.Equation")
        self.assertEqual(by_key[f"{MACHINE_CLASSES}\\formularly\\shell\\open\\command"], f'"{exe}" "%1"')
        self.assertFalse(any(k.startswith("HKCU:") for k in by_key), "machine-wide plan writes only HKLM")
        self.assertEqual(plan["registryRoots"], ALLOWED_MACHINE_ROOTS)

    def test_machine_wide_default_install_dir_is_under_program_files(self):
        result = run_pwsh([
            "-File", str(INSTALL),
            "-SourceDir", str(ROOT),
            "-Binary", str(self.binary),
            "-DryRun",
            "-MachineWide",
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertIn("program files", plan["installDir"].lower())
        self.assertTrue(plan["installDir"].rstrip("\\/").endswith("Formularly"))

    def test_machine_wide_install_refuses_without_elevation_or_non_windows(self):
        if os.name == "nt" and is_elevated_windows():
            self.skipTest("elevated session; refusing to run a machine-wide install")
        result = run_pwsh([
            "-File", str(INSTALL),
            "-SourceDir", str(ROOT),
            "-Binary", str(self.binary),
            "-InstallDir", str(self.target),
            "-MachineWide",
            "-NoLaunch",
            "-SkipVerify",
        ])
        self.assertNotEqual(result.returncode, 0)
        message = (result.stderr + result.stdout).lower()
        self.assertTrue(
            "windows" in message or "elevated" in message or "administrator" in message,
            message,
        )
        self.assertFalse(self.target.exists(), "refused install must not create the target folder")

    def test_uninstall_dry_run_prints_plan_and_changes_nothing(self):
        result = run_pwsh(["-File", str(UNINSTALL), "-InstallDir", str(self.target), "-DryRun"])
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertTrue(plan["dryRun"])
        self.assertFalse(plan["exists"])
        self.assertEqual(plan["scope"], "user")
        self.assertFalse(plan["machineWide"])
        self.assertEqual(plan["installDir"], str(self.target))
        roots = plan["registryRoots"]
        self.assertEqual(roots, ALLOWED_USER_ROOTS)
        self.assertTrue(any(r.endswith("Formularly.Equation") for r in roots))
        self.assertTrue(any(r.endswith(r"CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}") for r in roots))
        self.assertTrue(any(r.endswith("Uninstall\\Formularly") for r in roots))
        for root in roots:
            self.assertNotIn(root, SHARED_PARENTS)
        self.assertFalse(self.target.exists())

    def test_uninstall_dry_run_machine_wide_lists_hklm_roots(self):
        result = run_pwsh(["-File", str(UNINSTALL), "-InstallDir", str(self.target), "-DryRun", "-MachineWide"])
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertTrue(plan["dryRun"])
        self.assertEqual(plan["scope"], "machine")
        self.assertTrue(plan["machineWide"])
        self.assertTrue(plan["requiresElevation"])
        self.assertEqual(plan["registryRoots"], ALLOWED_MACHINE_ROOTS)
        for root in plan["registryRoots"]:
            self.assertTrue(root.startswith("HKLM:"), root)
            self.assertNotIn(root, SHARED_PARENTS)
        self.assertFalse(self.target.exists())

    def test_uninstall_dry_run_reports_installation_markers(self):
        missing = run_pwsh(["-File", str(UNINSTALL), "-InstallDir", str(self.target), "-DryRun"])
        self.assertEqual(missing.returncode, 0, missing.stderr)
        self.assertFalse(json.loads(missing.stdout)["isFormularlyInstallation"])
        plain = self.dir / "plain"
        plain.mkdir()
        (plain / "notes.txt").write_text("keep", encoding="utf-8")
        result = run_pwsh(["-File", str(UNINSTALL), "-InstallDir", str(plain), "-DryRun"])
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertTrue(plan["exists"])
        self.assertFalse(plan["isFormularlyInstallation"])
        install_dir = make_fake_install(self.dir / "fake-install")
        result = run_pwsh(["-File", str(UNINSTALL), "-InstallDir", str(install_dir), "-DryRun"])
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(result.stdout)
        self.assertTrue(plan["exists"])
        self.assertTrue(plan["isFormularlyInstallation"])
        self.assertTrue((install_dir / "formularly.exe").exists())

    def test_uninstall_refuses_folder_that_is_not_a_formularly_installation(self):
        plain = self.dir / "not-formularly"
        plain.mkdir()
        marker = plain / "keep.txt"
        marker.write_text("keep", encoding="utf-8")
        result = run_pwsh(["-File", str(UNINSTALL), "-InstallDir", str(plain), "-Quiet"])
        self.assertNotEqual(result.returncode, 0)
        output = result.stdout + result.stderr
        self.assertIn("Refusing", output)
        self.assertIn("Formularly", output)
        self.assertTrue(marker.exists(), "a refused uninstall must not delete files")
        self.assertTrue(plain.exists())

    def test_uninstall_refuses_exe_without_scripts_folder(self):
        folder = self.dir / "exe-only"
        folder.mkdir()
        (folder / "formularly.exe").write_bytes(b"MZ fake executable")
        result = run_pwsh(["-File", str(UNINSTALL), "-InstallDir", str(folder), "-Quiet"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Refusing", result.stdout + result.stderr)
        self.assertTrue((folder / "formularly.exe").exists())

    def test_uninstall_refuses_source_checkout_folder(self):
        checkout = make_fake_install(self.dir / "checkout")
        (checkout / ".git").mkdir()
        result = run_pwsh(["-File", str(UNINSTALL), "-InstallDir", str(checkout), "-Quiet"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Refusing", result.stdout + result.stderr)
        self.assertTrue((checkout / "formularly.exe").exists())
        self.assertTrue((checkout / ".git").exists())

    def test_uninstall_refuses_root_and_home_folders(self):
        protected = [str(Path.home())]
        if os.name == "nt":
            protected.append("C:\\")
        else:
            protected.append("/")
        for path in protected:
            script = "\n".join([
                "try {",
                "  [void](Assert-FormularlyRemovalTarget -Path " + ps_quote(path) + ")",
                "  Write-Output 'ACCEPTED'",
                "  exit 1",
                "} catch {",
                "  Write-Output $_.Exception.Message",
                "}",
            ])
            result = run_common(script)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Refusing", result.stdout, path)

    def test_uninstall_refuses_linked_folder(self):
        if os.name == "nt":
            self.skipTest("creating symbolic links needs developer mode or administrator rights on Windows")
        real = make_fake_install(self.dir / "real-install")
        link = self.dir / "linked-install"
        link.symlink_to(real, target_is_directory=True)
        result = run_pwsh(["-File", str(UNINSTALL), "-InstallDir", str(link), "-Quiet"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Refusing", result.stdout + result.stderr)
        self.assertTrue((real / "formularly.exe").exists())

    def test_uninstall_accepts_fake_installation_up_to_the_platform_guard(self):
        if os.name == "nt":
            self.skipTest("a non-dry-run uninstall on Windows would remove the real per-user registration")
        install_dir = make_fake_install(self.dir / "installed-fake")
        result = run_pwsh(["-File", str(UNINSTALL), "-InstallDir", str(install_dir), "-Quiet"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Windows", result.stdout + result.stderr)
        self.assertTrue((install_dir / "formularly.exe").exists())
        self.assertTrue((install_dir / "scripts" / "windows").is_dir())

    def test_install_refuses_to_touch_the_system_on_non_windows(self):
        if os.name == "nt":
            self.skipTest("non-Windows guard")
        result = run_pwsh([
            "-File", str(INSTALL), "-SourceDir", str(ROOT), "-Binary", str(self.binary),
            "-InstallDir", str(self.target), "-NoLaunch", "-SkipVerify",
        ])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Windows", result.stderr + result.stdout)
        self.assertFalse(self.target.exists())

    def test_scripts_parse_without_errors(self):
        for script in (COMMON, INSTALL, UNINSTALL, VERIFY, CHECK_OLE, CHECK_WORD, CHECK_SCRIPTS):
            result = run_pwsh([
                "-Command",
                "$e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile('"
                + str(script) + "', [ref]$null, [ref]$e); if ($e.Count -gt 0) { $e | ForEach-Object { $_.Message }; exit 1 }",
            ])
            self.assertEqual(result.returncode, 0, f"{script.name}: {result.stdout} {result.stderr}")

    def test_check_ole_probes_both_registry_views_and_activation(self):
        text = CHECK_OLE.read_text(encoding="utf-8")
        for needle in (
            "Registry64", "Registry32", "CoGetClassObject", "CoCreateInstance",
            "CLSCTX_LOCAL_SERVER", "SysWOW64", "ValidateOnly", "SelfTest",
            "Select-FormularlyProbeProcesses", "Get-FormularlyProcesses",
            "CreationDate", "-Embedding", "ExecutablePath", "ParentProcessId",
            "ParentName", "Get-FormularlyExecutableFromCommandLine",
            "Test-FormularlyServerExecutable", "Test-FormularlyForeignParent",
            "Get-FormularlyServerPathsFromRegistry", "New-FormularlyStartedProcessEntry",
            "IdentifiedBy",
        ):
            self.assertIn(needle, text)
        self.assertNotIn("(no server process seen)", text)
        # The selection helper ignores pre-existing and unrelated Formularly
        # processes (for example a concurrent serve process), selects fresh
        # -Embedding processes started by the probe, and still identifies a new
        # process whose command line is unavailable from its executable path
        # or parent process and its creation time.
        selftest = run_pwsh(["-File", str(CHECK_OLE), "-SelfTest"])
        self.assertEqual(selftest.returncode, 0, selftest.stdout + selftest.stderr)
        report = json.loads(selftest.stdout)
        self.assertTrue(report["ok"])
        self.assertTrue(report["serverPathsOk"])
        self.assertEqual(report["selected"], report["expected"])
        self.assertEqual(report["selected"], [300, 400, 800])
        empty = report["emptyCommandLine"]
        self.assertTrue(empty["ok"])
        self.assertEqual(empty["selected"], empty["expected"])
        self.assertEqual(empty["selected"], [810, 820, 860])
        matches = {entry["Id"]: entry["IdentifiedBy"] for entry in empty["matches"]}
        self.assertEqual(matches[810], "executable-path")
        self.assertEqual(matches[820], "parent-process")
        self.assertEqual(matches[860], "executable-path")
        for case in (
            "empty command line with registered executable path selected",
            "empty command line matched by parent process selected",
            "empty command line with unrelated executable path ignored",
            "old empty command line process ignored",
            "pre-existing empty command line process ignored",
            "registered executable path matched without case sensitivity",
            "empty command line with unrelated parent ignored",
            "LocalServer32 executable paths read from quoted and unquoted registry values",
        ):
            self.assertIn(case, report["cases"])
        # Only the process started by this probe is reported and stopped;
        # pre-existing and unrelated Formularly processes are left alone.
        self.assertIn("LocalServer32", text)
        start = text.index("if (-not $NoLaunch) {")
        block = text[start:start + 1200]
        self.assertIn("Select-FormularlyProbeProcesses", block)
        self.assertIn("Stop-Process -Id $process.Id", block)
        self.assertNotIn("CommandLine -match", block)
        forced = run_pwsh(["-File", str(CHECK_OLE)], env={"FORMULARLY_FORCE_NON_WINDOWS": "1"})
        self.assertNotEqual(forced.returncode, 0)
        self.assertIn("Windows COM registration", forced.stdout + forced.stderr)
        if os.name == "nt":
            result = run_pwsh(["-File", str(CHECK_OLE), "-ValidateOnly", "-Json"])
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            report = json.loads(result.stdout)
            self.assertTrue(report["ok"])
            self.assertTrue(report["windows"])
            self.assertFalse(report["probed"])

    def test_check_word_reports_protected_view_state_and_ole_class(self):
        text = CHECK_WORD.read_text(encoding="utf-8")
        for needle in (
            "ProtectedViewWindows", "Protected View", "Enable Editing",
            "OLEFormat.ProgID", "OLEFormat.ClassType", "protectedViewMessage",
            "ControlDocument", "EnableEditing", "Json", "protected view: yes",
            "E_FAIL", "applies to the equation objects of other editors as well",
        ):
            self.assertIn(needle, text)
        forced = run_pwsh(["-File", str(CHECK_WORD), "-Document", "missing.docx"],
                          env={"FORMULARLY_FORCE_NON_WINDOWS": "1"})
        self.assertNotEqual(forced.returncode, 0)
        self.assertIn("Windows", forced.stdout + forced.stderr)

    def test_scripts_contain_no_python_environment_setup(self):
        names = ["install.ps1", "uninstall.ps1", "verify.ps1", "common.ps1", "install.cmd", "uninstall.cmd"]
        extra = WIN / "install-machine.cmd"
        if extra.exists():
            names.append("install-machine.cmd")
        extra = WIN / "uninstall-machine.cmd"
        if extra.exists():
            names.append("uninstall-machine.cmd")
        for name in names:
            text = (WIN / name).read_text(encoding="utf-8").lower()
            for forbidden in ("formularly_launch.py", "pyinstaller", "wheelhouse", "pip install", "venvscript", "-m venv", "requirements.txt"):
                self.assertNotIn(forbidden, text, f"{name} mentions {forbidden}")
        self.assertFalse((WIN / "payload" / "formularly_launch.py").exists())

    def test_cmd_wrappers_call_the_powershell_scripts(self):
        install_cmd = (WIN / "install.cmd").read_text(encoding="utf-8")
        uninstall_cmd = (WIN / "uninstall.cmd").read_text(encoding="utf-8")
        self.assertIn('install.ps1" %*', install_cmd)
        self.assertIn('uninstall.ps1" %*', uninstall_cmd)
        self.assertIn("ExecutionPolicy Bypass", install_cmd)
        self.assertIn("ExecutionPolicy Bypass", uninstall_cmd)

    def test_verify_runs_version_and_selftest(self):
        fake = write_standin(self.dir, "formularly", expected_version())
        snapshot = write_snapshot(self.dir / "user-snapshot.json", registry_entries(fake))
        result = run_pwsh([
            "-File", str(VERIFY), "-InstallDir", str(self.target), "-Binary", str(fake),
            "-RegistrySnapshot", str(snapshot),
        ])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["scope"], "user")
        self.assertFalse(report["machineWide"])
        self.assertEqual(report["version"], f"Formularly {expected_version()}")
        self.assertTrue(report["selftestOk"])
        self.assertIn("19/19 checks passed", report["selftest"])
        self.assertEqual(report["registryRoots"], ALLOWED_USER_ROOTS)
        self.assertTrue(report["registryChecked"])
        self.assertTrue(report["registryOk"])
        self.assertEqual(report["registrySource"], "snapshot")
        self.assertEqual(report["registryProblems"], [])

    def test_verify_machine_wide_reports_hklm_roots(self):
        fake = write_standin(self.dir, "formularly", expected_version())
        snapshot = write_snapshot(self.dir / "machine-snapshot.json", registry_entries(fake, "Machine"))
        result = run_pwsh([
            "-File", str(VERIFY), "-InstallDir", str(self.target), "-Binary", str(fake),
            "-MachineWide", "-RegistrySnapshot", str(snapshot),
        ])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["scope"], "machine")
        self.assertTrue(report["machineWide"])
        self.assertEqual(report["registryRoots"], ALLOWED_MACHINE_ROOTS)
        self.assertEqual(report["registryOk"], True)
        self.assertTrue(report["registryChecked"])
        self.assertEqual(report["registrySource"], "snapshot")
        self.assertEqual(report["registryProblems"], [])

    def test_verify_reports_a_failing_binary(self):
        bad = write_standin(self.dir, "bad", expected_version(), fail=True)
        result = run_pwsh([
            "-File", str(VERIFY), "-InstallDir", str(self.target), "-Binary", str(bad), "-SkipRegistry",
        ])
        self.assertNotEqual(result.returncode, 0)
        report = json.loads(result.stdout)
        self.assertFalse(report["ok"])
        self.assertFalse(report["registryChecked"])

    def test_verify_reports_missing_executable(self):
        result = run_pwsh(["-File", str(VERIFY), "-InstallDir", str(self.target), "-SkipRegistry"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("executable not found", result.stdout.lower())

    def test_verify_skip_registry_leaves_registry_unchecked(self):
        fake = write_standin(self.dir, "formularly", expected_version())
        result = run_pwsh([
            "-File", str(VERIFY), "-InstallDir", str(self.target), "-Binary", str(fake), "-SkipRegistry",
        ])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertFalse(report["registryChecked"])
        self.assertTrue(report["registryOk"])
        self.assertEqual(report["registrySource"], "skipped")
        self.assertEqual(report["registryProblems"], [])

    def test_verify_snapshot_reports_missing_and_wrong_values(self):
        fake = write_standin(self.dir, "formularly", expected_version())
        entries = registry_entries(fake)
        local_server = None
        dropped_key = None
        for entry in entries:
            key = entry["Key"].rstrip("\\")
            if key.endswith("CLSID\\" + CLSID + "\\LocalServer32"):
                local_server = entry
            elif key.endswith("Formularly.Equation\\CLSID"):
                dropped_key = key
        self.assertIsNotNone(local_server)
        self.assertIsNotNone(dropped_key)
        kept = [entry for entry in entries if entry["Key"].rstrip("\\") != dropped_key]
        local_server["Value"] = '"C:\\Other\\formularly.exe"'
        snapshot = write_snapshot(self.dir / "bad-snapshot.json", kept)
        result = run_pwsh([
            "-File", str(VERIFY), "-InstallDir", str(self.target), "-Binary", str(fake),
            "-RegistrySnapshot", str(snapshot),
        ])
        self.assertNotEqual(result.returncode, 0)
        report = json.loads(result.stdout)
        self.assertFalse(report["ok"])
        self.assertTrue(report["versionOk"])
        self.assertTrue(report["selftestOk"])
        self.assertTrue(report["registryChecked"])
        self.assertFalse(report["registryOk"])
        self.assertEqual(report["registrySource"], "snapshot")
        problems = "\n".join(report["registryProblems"])
        self.assertIn("LocalServer32 [(default)]", problems)
        self.assertIn("Formularly.Equation\\CLSID [(default)]", problems)
        self.assertLessEqual(len(report["registryProblems"]), 8)

    def test_verify_snapshot_accepts_plan_shape(self):
        fake = write_standin(self.dir, "formularly", expected_version())
        snapshot = self.dir / "plan-snapshot.json"
        snapshot.write_text(
            json.dumps({"product": "Formularly", "registry": registry_entries(fake)}),
            encoding="utf-8",
        )
        result = run_pwsh([
            "-File", str(VERIFY), "-InstallDir", str(self.target), "-Binary", str(fake),
            "-RegistrySnapshot", str(snapshot),
        ])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["registrySource"], "snapshot")
        self.assertTrue(report["registryOk"])

    def test_verify_snapshot_missing_file_fails_cleanly(self):
        fake = write_standin(self.dir, "formularly", expected_version())
        result = run_pwsh([
            "-File", str(VERIFY), "-InstallDir", str(self.target), "-Binary", str(fake),
            "-RegistrySnapshot", str(self.dir / "missing-snapshot.json"),
        ])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("snapshot", (result.stdout + result.stderr).lower())

    def test_per_user_install_and_uninstall_plans_are_consistent(self):
        plan = json.loads(plan_for(self.target, self.binary).stdout)
        self.assertEqual(plan["scope"], "user")
        self.assertFalse(plan["machineWide"])
        self.assertEqual(plan["registryRoots"], ALLOWED_USER_ROOTS)
        targets = {entry["To"] for entry in plan["files"]}
        self.assertIn(str(self.target / "scripts" / "windows" / "check-ole.ps1"), targets)
        uninstall = json.loads(run_pwsh([
            "-File", str(UNINSTALL), "-InstallDir", str(self.target), "-DryRun",
        ]).stdout)
        self.assertEqual(uninstall["registryRoots"], plan["registryRoots"])
        self.assertEqual(uninstall["scope"], "user")
        self.assertFalse(uninstall["machineWide"])
        self.assertIn("dataFolders", uninstall)
        self.assertFalse(self.target.exists(), "dry-run plans must not create the install folder")

    # -- registry API, exact value kinds and error messages -------------------

    def test_registry_helpers_use_dotnet_api_with_exact_value_kinds(self):
        common_text = COMMON.read_text(encoding="utf-8")
        for needle in (
            "[Microsoft.Win32.RegistryKey]::OpenBaseKey",
            ".CreateSubKey(",
            ".SetValue(",
            ".DeleteSubKeyTree(",
            "[Microsoft.Win32.RegistryValueKind]::DWord",
            "[Microsoft.Win32.RegistryValueKind]::String",
            "RegistryValueOptions]::DoNotExpandEnvironmentNames",
        ):
            self.assertIn(needle, common_text)
        for function_name, forbidden in (
            ("Write-FormularlyRegistryEntries", ("New-Item", "Set-ItemProperty", "Remove-Item")),
            ("Remove-FormularlyRegistryRoots", ("Remove-Item", "New-Item", "Set-ItemProperty")),
            ("Write-FormularlyRegistryValue", ("New-Item", "Set-ItemProperty", "Remove-Item")),
        ):
            start = common_text.index("function " + function_name + " {")
            next_function = common_text.find("\nfunction ", start + 1)
            body = common_text[start:next_function if next_function >= 0 else len(common_text)]
            for needle in forbidden:
                self.assertNotIn(needle, body, f"{function_name} still uses the PowerShell registry provider")
        for script in (INSTALL, UNINSTALL, VERIFY):
            text = script.read_text(encoding="utf-8")
            self.assertNotIn("Write-Error", text, f"{script.name} must report the real error text")
            self.assertIn("Write-FormularlyFailure", text)

    def test_registry_location_parser_preserves_hives_and_views(self):
        cases = [
            (r"HKCU:\Software\Classes\Formularly.Equation", "HKCU", r"Software\Classes\Formularly.Equation"),
            (r"HKLM:\Software\Classes\WOW6432Node\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}", "HKLM", r"Software\Classes\WOW6432Node\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}"),
            (r"Registry::HKEY_LOCAL_MACHINE\Software\Classes\.eqe", "HKLM", r"Software\Classes\.eqe"),
            (r"HKEY_CURRENT_USER\Software\Classes\formularly", "HKCU", r"Software\Classes\formularly"),
        ]
        for key, hive, subkey in cases:
            result = common_json("Split-FormularlyRegistryLocation -Key " + ps_quote(key))
            self.assertEqual(result["Hive"], hive)
            self.assertEqual(result["SubKey"], subkey)
        bad = run_common(
            "try { [void](Split-FormularlyRegistryLocation -Key 'Software\\Classes\\Formularly.Equation'); Write-Output 'accepted' } "
            "catch { Write-Output $_.Exception.Message }"
        )
        self.assertEqual(bad.returncode, 0, bad.stdout + bad.stderr)
        self.assertIn("Unsupported registry key", bad.stdout)

    def test_registry_entries_and_uninstall_values_have_exact_kinds(self):
        plan = json.loads(plan_for(self.target, self.binary, "-MachineWide").stdout)
        for entry in plan["registry"]:
            self.assertEqual(entry.get("Kind"), "String", entry)
        values = common_json(
            "@(Get-FormularlyUninstallRegistryValues -Version '" + expected_version() + "' -InstallDir 'C:\\Program Files\\Formularly' "
            "-ExePath 'C:\\Program Files\\Formularly\\formularly.exe' -UninstallString 'powershell -File uninstall.ps1')"
        )
        by_name = {item["Name"]: item for item in values}
        self.assertEqual(by_name["DisplayName"]["Value"], "Formularly")
        self.assertEqual(by_name["DisplayVersion"]["Value"], expected_version())
        self.assertEqual(by_name["Publisher"]["Value"], "Formularly")
        self.assertEqual(by_name["InstallLocation"]["Value"], "C:\\Program Files\\Formularly")
        self.assertEqual(by_name["DisplayIcon"]["Value"], "C:\\Program Files\\Formularly\\formularly.exe,0")
        self.assertEqual(by_name["UninstallString"]["Value"], "powershell -File uninstall.ps1")
        self.assertEqual(by_name["NoModify"]["Value"], 1)
        self.assertEqual(by_name["NoRepair"]["Value"], 1)
        self.assertEqual(by_name["NoModify"]["Kind"], "DWord")
        self.assertEqual(by_name["NoRepair"]["Kind"], "DWord")
        for name in ("DisplayName", "DisplayVersion", "Publisher", "InstallLocation", "DisplayIcon", "UninstallString"):
            self.assertEqual(by_name[name]["Kind"], "String")

    @unittest.skipUnless(os.name != "nt", "writing the Windows registry is only refused on non-Windows hosts")
    def test_registry_writer_refuses_non_windows_without_changing_anything(self):
        script = "\n".join([
            "try {",
            "  Write-FormularlyRegistryEntries -Entries @(@{ Key = 'HKCU:\\Software\\Classes\\Formularly.Equation'; Name = ''; Value = 'x'; Kind = 'String' }) -Scope User",
            "  Write-Output 'accepted'",
            "  exit 1",
            "} catch { Write-Output $_.Exception.Message }",
        ])
        result = run_common(script)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Windows", result.stdout)

    def test_inner_exception_message_reaches_error_output_and_log(self):
        log_file = self.dir / "install-error.log"
        script = "\n".join([
            "try {",
            "  $inner = New-Object System.UnauthorizedAccessException('Requested registry access is not allowed.')",
            "  $outer = New-Object System.InvalidOperationException('Could not write the COM class.', $inner)",
            "  throw $outer",
            "} catch {",
            "  [void](Write-FormularlyFailure -ErrorRecord $_ -LogFile " + ps_quote(str(log_file)) + ")",
            "}",
        ])
        result = run_common(script)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        output = result.stdout + result.stderr
        self.assertIn("Could not write the COM class.", output)
        self.assertIn("Requested registry access is not allowed.", output)
        self.assertTrue(log_file.is_file())
        self.assertIn("Requested registry access is not allowed.", log_file.read_text(encoding="utf-8"))

    def test_install_failure_writes_real_message_to_stderr_and_log(self):
        if os.name == "nt":
            self.skipTest("the non-Windows guard only fires on other systems")
        log_file = self.dir / "install.log"
        result = run_pwsh([
            "-File", str(INSTALL), "-SourceDir", str(ROOT), "-Binary", str(self.binary),
            "-InstallDir", str(self.target), "-NoLaunch", "-SkipVerify", "-LogFile", str(log_file),
        ])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Formularly:", result.stderr)
        self.assertIn("Windows", result.stderr)
        self.assertTrue(log_file.is_file())
        self.assertIn("Formularly:", log_file.read_text(encoding="utf-8"))

    def test_plan_installs_check_ole_and_shortcuts_start_formularly_exe(self):
        plan = json.loads(plan_for(self.target, self.binary, "-MachineWide").stdout)
        targets = {entry["To"] for entry in plan["files"]}
        self.assertIn(str(self.target / "scripts" / "windows" / "check-ole.ps1"), targets)
        for shortcut in plan["shortcuts"]:
            self.assertTrue(shortcut["Target"].lower().endswith("formularly.exe"), shortcut)
        self.assertEqual(plan["userDataFolders"], ["ole", "runtime", "certificates"])

    # -- local data cleanup and script uninstall options ------------------------

    def test_uninstall_dry_run_reports_data_folders_and_flags(self):
        data_dir = self.dir / "Formularly"
        for name in ("ole", "runtime", "certificates"):
            (data_dir / name).mkdir(parents=True)
        (data_dir / "keep.txt").write_text("keep", encoding="utf-8")
        base_args = ["-File", str(UNINSTALL), "-InstallDir", str(self.target), "-DryRun", "-DataDir", str(data_dir)]
        kept = json.loads(run_pwsh(base_args + ["-KeepData"]).stdout)
        self.assertFalse(kept["removeData"])
        self.assertEqual(sorted(Path(p).name for p in kept["dataExisting"]), ["certificates", "ole", "runtime"])
        self.assertEqual(kept["dataFolders"], ["ole", "runtime", "certificates"])
        removed = json.loads(run_pwsh(base_args + ["-RemoveData"]).stdout)
        self.assertTrue(removed["removeData"])
        self.assertFalse(removed["askData"])
        for name in ("ole", "runtime", "certificates"):
            self.assertTrue((data_dir / name).is_dir(), "dry run must not remove data folders")

    def test_remove_user_data_only_touches_formularly_owned_folders(self):
        data_dir = self.dir / "Formularly"
        for name in ("ole", "runtime", "certificates"):
            (data_dir / name).mkdir(parents=True)
            (data_dir / name / "item.txt").write_text(name, encoding="utf-8")
        (data_dir / "keep.txt").write_text("keep", encoding="utf-8")
        other = data_dir / "other"
        other.mkdir()
        script = "\n".join([
            "$validated = @(Remove-FormularlyUserData -DataDir " + ps_quote(str(data_dir)) + " -ValidateOnly)",
            "Write-Output ('validated:' + $validated.Count)",
            "$removed = @(Remove-FormularlyUserData -DataDir " + ps_quote(str(data_dir)) + ")",
            "Write-Output ('removed:' + $removed.Count)",
        ])
        result = run_common(script)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("validated:3", result.stdout)
        self.assertIn("removed:3", result.stdout)
        for name in ("ole", "runtime", "certificates"):
            self.assertFalse((data_dir / name).exists())
        self.assertTrue((data_dir / "keep.txt").is_file())
        self.assertTrue(other.is_dir())

    def test_remove_user_data_retry_options_remove_all_three(self):
        data_dir = self.dir / "Formularly"
        for name in ("ole", "runtime", "certificates"):
            (data_dir / name).mkdir(parents=True)
            (data_dir / name / "item.txt").write_text(name, encoding="utf-8")
        script = "\n".join([
            "$removed = @(Remove-FormularlyUserData -DataDir " + ps_quote(str(data_dir))
            + " -Attempts 2 -RetryDelayMilliseconds 0)",
            "Write-Output ('removed:' + $removed.Count)",
        ])
        result = run_common(script)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("removed:3", result.stdout)
        for name in ("ole", "runtime", "certificates"):
            self.assertFalse((data_dir / name).exists())
        self.assertFalse(data_dir.exists())

    def test_remove_user_data_failure_is_reported_in_plain_words(self):
        if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
            self.skipTest("root can delete through read-only folder permissions")
        data_dir = self.dir / "Formularly"
        runtime = data_dir / "runtime"
        runtime.mkdir(parents=True)
        (runtime / "locked.txt").write_text("locked", encoding="utf-8")
        if os.name == "nt":
            handle = open(runtime / "locked.txt", "rb")
            restore = handle.close
        else:
            data_dir.chmod(0o555)
            restore = lambda: data_dir.chmod(0o755)
        try:
            script = "\n".join([
                "try {",
                "  [void](Remove-FormularlyUserData -DataDir " + ps_quote(str(data_dir))
                + " -Attempts 2 -RetryDelayMilliseconds 0)",
                "  Write-Output 'REMOVED'",
                "} catch { Write-Output ('ERROR:' + $_.Exception.Message) }",
            ])
            result = run_common(script)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            if "REMOVED" in result.stdout:
                self.skipTest("this filesystem did not enforce the lock/read-only condition")
            self.assertIn("Could not remove Formularly data folder", result.stdout)
            self.assertIn("runtime", result.stdout)
            self.assertIn("delete the folder yourself", result.stdout)
        finally:
            restore()

    def test_user_data_safety_check_refuses_foreign_folders(self):
        foreign = self.dir / "OtherFolder"
        foreign.mkdir()
        paths = [str(foreign), str(Path.home())]
        if os.name == "nt":
            paths.append("C:\\")
        else:
            paths.append("/")
        for path in paths:
            script = "\n".join([
                "try {",
                "  [void](Assert-FormularlyUserDataDir -Path " + ps_quote(path) + ")",
                "  Write-Output 'ACCEPTED'",
                "  exit 1",
                "} catch { Write-Output $_.Exception.Message }",
            ])
            result = run_common(script)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Refusing", result.stdout, path)

    def test_readme_documents_native_install_and_options(self):
        text = (WIN / "README.md").read_text(encoding="utf-8")
        for phrase in (
            "-DryRun", "LocalServer32", "Formularly.Equation", "-InstallDir", "uninstall.ps1", "verify.ps1",
            "-MachineWide", "HKLM", "WOW6432Node", "elevated", "per-user",
        ):
            self.assertIn(phrase, text)
        self.assertNotIn("wheelhouse", text.lower())
        self.assertNotIn("pyinstaller", text.lower())


def make_msi_source(base: Path, version: str = expected_version()) -> Path:
    source = base / "source"
    core = source / "native" / "crates" / "formularly-core" / "src"
    core.mkdir(parents=True)
    (core / "lib.rs").write_text(
        'pub const PRODUCT_VERSION: &str = "' + version + '";\n', encoding="utf-8"
    )
    for relative, data in (
        ("app/index.html", "<!doctype html><title>Formularly</title>"),
        ("app/js/core/engine.js", "export const answer = 42;\n"),
        ("data/symbols.json", '{"symbols": []}\n'),
        ("office/word-addin/manifest.xml", "<OfficeApp/>\n"),
        ("examples/quadratic-formula.eqe", "eqe test payload\n"),
        ("LICENSE", "MIT License\n"),
        ("README.md", "# Formularly\n"),
        ("THIRD_PARTY_NOTICES.md", "Notices\n"),
    ):
        target = source / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(data, encoding="utf-8")
    shutil.copytree(WIN, source / "scripts" / "windows", ignore=shutil.ignore_patterns("tests", "__pycache__"))
    return source


class WindowsMsiPackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="formularly-msi-test-")
        self.dir = Path(self.tmp.name)
        self.source = make_msi_source(self.dir)
        self.binary = self.dir / "formularly.exe"
        self.desktop = self.dir / "formularly-desktop.exe"
        self.binary.write_bytes(pe_executable(marker=b"formularly executable fixture"))
        self.desktop.write_bytes(pe_executable(marker=b"formularly desktop fixture"))
        self.window = self.dir / "formularly-window.exe"
        self.window.write_bytes(pe_executable(marker=b"formularly window host fixture"))
        self.remove_data = self.dir / "formularly_uninstall_ca.dll"
        self.remove_data.write_bytes(pe_executable(marker=b"formularly uninstall helper fixture"))

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, **kwargs):
        options = dict(
            source_root=self.source,
            binary=self.binary,
            desktop_binary=self.desktop,
            window_binary=self.window,
            version=expected_version(),
            remove_data_binary=self.remove_data,
        )
        options.update(kwargs)
        return build_msi.build_package(**options)

    def test_msi_contains_expected_tables_files_registry_and_shortcuts(self):
        msi_bytes, metadata, expected_files = self.build()
        self.assertTrue(metadata["ok"])
        package = msi_format.read_msi(msi_bytes)
        report = msi_format.validate_msi(msi_bytes, expected_files=expected_files)
        self.assertTrue(report["ok"], report["problems"])
        self.assertEqual(report["product_version"], expected_version())
        self.assertEqual(report["product_name"], "Formularly")
        self.assertEqual(report["registry_values"], 56)
        self.assertEqual(report["shortcuts"], 2)
        self.assertEqual(report["summary"]["template"], "x64;1033")
        self.assertEqual(report["summary"]["revision"], metadata["packageCode"])
        self.assertGreaterEqual(report["summary"]["page_count"], 200)
        self.assertEqual(report["summary"]["word_count"], 2)

        properties = {row["Property"]: row["Value"] for row in package.tables["Property"]}
        self.assertEqual(properties["ALLUSERS"], "1")
        self.assertEqual(properties["ARPNOMODIFY"], "1")
        self.assertEqual(properties["ARPNOREPAIR"], "1")
        self.assertEqual(properties["ARPPRODUCTICON"], "Formularly.ico")
        self.assertEqual(properties["ProductCode"], metadata["productCode"])
        self.assertEqual(properties["UpgradeCode"], metadata["upgradeCode"])
        for key in ("productCode", "upgradeCode", "packageCode"):
            self.assertRegex(metadata[key], r"^\{[0-9A-F-]{36}\}$")

        directories = {row["Directory"]: row for row in package.tables["Directory"]}
        self.assertEqual(directories["TARGETDIR"]["Directory_Parent"], None)
        self.assertEqual(directories["INSTALLDIR"]["Directory_Parent"], "ProgramFiles64Folder")
        self.assertIn("Formularly", directories["INSTALLDIR"]["DefaultDir"])
        self.assertEqual(directories["ProgramMenuFolder"]["Directory_Parent"], "TARGETDIR")
        self.assertEqual(directories["DesktopFolder"]["Directory_Parent"], "TARGETDIR")

        file_rows = {row["File"]: row for row in package.tables["File"]}
        file_names = [str(row["FileName"]).split("|")[-1] for row in package.tables["File"]]
        for required in (
            "formularly.exe", "formularly-desktop.exe", "formularly-window.exe", "LICENSE", "README.md",
            "THIRD_PARTY_NOTICES.md", "VERSION", "formularly.ico", "check-ole.ps1",
            "index.html", "symbols.json", "manifest.xml", "quadratic-formula.eqe",
        ):
            self.assertIn(required, file_names)
        self.assertEqual([int(row["Sequence"]) for row in package.tables["File"]], list(range(1, len(file_rows) + 1)))
        for row in package.tables["File"]:
            self.assertEqual(int(row["Attributes"]), 16384)
        components = {row["Component"]: row for row in package.tables["Component"]}
        for row in package.tables["File"]:
            component = components[row["Component_"]]
            self.assertEqual(component["KeyPath"], row["File"])
            self.assertEqual(int(component["Attributes"]), 256)
        exe_file_key = next(k for k, r in file_rows.items() if str(r["FileName"]).split("|")[-1].lower() == "formularly.exe")
        self.assertEqual(package.cab[exe_file_key], self.binary.read_bytes())
        window_file_key = next(k for k, r in file_rows.items() if str(r["FileName"]).split("|")[-1].lower() == "formularly-window.exe")
        self.assertEqual(package.cab[window_file_key], self.window.read_bytes())
        self.assertIn("check-ole.ps1", [str(row["FileName"]).split("|")[-1].lower() for row in package.tables["File"]])

        shortcuts = {row["Shortcut"]: row for row in package.tables["Shortcut"]}
        self.assertEqual(set(shortcuts), {"StartMenuShortcut", "DesktopShortcut"})
        exe_key = next(k for k, r in file_rows.items() if str(r["FileName"]).split("|")[-1].lower() == "formularly.exe")
        for row in shortcuts.values():
            self.assertEqual(row["Target"], "[#" + exe_key + "]")
            self.assertEqual(row["WkDir"], "INSTALLDIR")
            self.assertEqual(row["Icon_"], "Formularly.ico")
            self.assertEqual(row["Component_"], components[row["Component_"]]["Component"])
            self.assertEqual(components[row["Component_"]]["KeyPath"], exe_key)

        # Both COM registry views and the protocol association are present.
        registry = package.tables["Registry"]
        keys = {str(row["Key"]) for row in registry}
        for expected in (
            r"Software\Classes\Formularly.Equation\CLSID",
            r"Software\Classes\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}\LocalServer32",
            r"Software\Classes\WOW6432Node\Formularly.Equation\CLSID",
            r"Software\Classes\WOW6432Node\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}\LocalServer32",
            r"Software\Classes\.eqe",
            r"Software\Classes\formularly\shell\open\command",
        ):
            self.assertIn(expected, keys)
        for row in registry:
            self.assertEqual(int(row["Root"]), 2)
        registry_components = {row["Component_"] for row in registry}
        self.assertEqual(registry_components, {"CmpRegistry64", "CmpRegistry32"})
        for name in registry_components:
            self.assertEqual(int(components[name]["Attributes"]), 260)
            self.assertEqual(components[name]["KeyPath"] and True, True)
        exe_values = [str(row.get("Value") or "") for row in registry if "formularly.exe" in str(row.get("Value") or "").lower()]
        self.assertGreaterEqual(len(exe_values), 9)
        for value in exe_values:
            self.assertIn("[INSTALLDIR]", value)
            self.assertNotIn("C:\\Program Files", value, value)
        # Windows Installer resolves [INSTALLDIR] with its trailing backslash, so
        # no separator follows the token (measured: "\\formularly.exe" otherwise).
        self.assertTrue(any(value == '"[INSTALLDIR]formularly.exe"' for value in exe_values))
        self.assertTrue(any(value == '"[INSTALLDIR]formularly.exe" --open-object "%1"' for value in exe_values))
        for value in exe_values:
            self.assertNotIn("[INSTALLDIR]\\", value, value)

        actions = {row["Action"]: row for row in package.tables["CustomAction"]}
        # Deferred, impersonated DLL custom action from the Binary table.
        remove_action = actions[msi_format.REMOVE_DATA_ACTION]
        self.assertEqual(remove_action["Type"] & msi_format.CUSTOM_ACTION_BASIC_MASK, msi_format.CUSTOM_ACTION_TYPE_DLL)
        self.assertEqual(remove_action["Type"], msi_format.CUSTOM_ACTION_TYPE_DLL | msi_format.CUSTOM_ACTION_IN_SCRIPT)
        self.assertTrue(remove_action["Type"] & msi_format.CUSTOM_ACTION_IN_SCRIPT)
        self.assertFalse(remove_action["Type"] & msi_format.CUSTOM_ACTION_NO_IMPERSONATE)
        self.assertFalse(remove_action["Type"] & (msi_format.CUSTOM_ACTION_ROLLBACK | msi_format.CUSTOM_ACTION_COMMIT))
        self.assertEqual(remove_action["Source"], msi_format.REMOVE_DATA_BINARY)
        self.assertEqual(remove_action["Target"], msi_format.REMOVE_DATA_ENTRY_POINT)
        setter = actions[msi_format.REMOVE_DATA_SET_DATA_ACTION]
        self.assertEqual(setter["Type"], msi_format.CUSTOM_ACTION_TYPE_PROPERTY)
        self.assertEqual(setter["Source"], msi_format.REMOVE_DATA_ACTION)
        self.assertEqual(setter["Target"], msi_format.REMOVE_DATA_CUSTOM_ACTION_DATA)
        self.assertEqual(setter["Target"], "base=[LocalAppDataFolder]Formularly;ui=[UILevel]")
        # System folder properties resolve with their trailing separator, so
        # this expands to %LOCALAPPDATA%\Formularly (not %LOCALAPPDATA%).
        resolved_data = setter["Target"].replace("[LocalAppDataFolder]", "C:\\Users\\Example\\AppData\\Local\\").replace("[UILevel]", "5")
        self.assertEqual(resolved_data, "base=C:\\Users\\Example\\AppData\\Local\\Formularly;ui=5")
        binary_rows = {row["Name"]: row for row in package.tables["Binary"]}
        self.assertEqual(binary_rows[msi_format.REMOVE_DATA_BINARY]["Data"], 1)
        helper_stream = msi_format.encode_stream_name("Binary." + msi_format.REMOVE_DATA_BINARY, False)
        self.assertEqual(package.streams[helper_stream], self.remove_data.read_bytes())
        self.assertNotIn("FormularlyUninstall.js", binary_rows)
        self.assertNotIn(msi_format.encode_stream_name("Binary.FormularlyUninstall.js", False), package.streams)
        self.assertNotIn("FormularlyUninstall.js", {str(row.get("Source") or "") for row in package.tables["CustomAction"]})
        sequence = {row["Action"]: row for row in package.tables["InstallExecuteSequence"]}
        self.assertEqual(sequence[msi_format.REMOVE_DATA_ACTION]["Condition"], msi_format.REMOVE_DATA_CONDITION)
        self.assertEqual(sequence[msi_format.REMOVE_DATA_SET_DATA_ACTION]["Condition"], msi_format.REMOVE_DATA_CONDITION)
        self.assertIn("REMOVE", sequence[msi_format.REMOVE_DATA_ACTION]["Condition"])
        self.assertIn("NOT UPGRADINGPRODUCTCODE", sequence[msi_format.REMOVE_DATA_ACTION]["Condition"])
        # Data is removed last, after RemoveFiles, so no uninstall action can
        # recreate the folders after the custom action has verified them. The
        # deferred action runs inside the execution script at this sequence
        # position; the immediate property setter runs while the script is
        # written, before the deferred action is queued.
        self.assertGreater(sequence[msi_format.REMOVE_DATA_ACTION]["Sequence"], sequence["InstallInitialize"]["Sequence"])
        self.assertGreater(sequence[msi_format.REMOVE_DATA_ACTION]["Sequence"], sequence["RemoveFiles"]["Sequence"])
        self.assertLess(sequence[msi_format.REMOVE_DATA_ACTION]["Sequence"], sequence["InstallFinalize"]["Sequence"])
        self.assertGreater(sequence[msi_format.REMOVE_DATA_SET_DATA_ACTION]["Sequence"], sequence["CostFinalize"]["Sequence"])
        self.assertLess(sequence[msi_format.REMOVE_DATA_SET_DATA_ACTION]["Sequence"], sequence[msi_format.REMOVE_DATA_ACTION]["Sequence"])
        ui_actions = {row["Action"] for row in package.tables["InstallUISequence"]}
        self.assertNotIn(msi_format.REMOVE_DATA_ACTION, ui_actions)
        self.assertNotIn(msi_format.REMOVE_DATA_SET_DATA_ACTION, ui_actions)
        # Version check and major-upgrade metadata.
        actions = {row["Action"]: row for row in package.tables["CustomAction"]}
        self.assertEqual(actions["FormularlyCheckInstalledVersion"]["Type"], 5)
        self.assertEqual(actions["FormularlyCheckInstalledVersion"]["Source"], "FormularlyVersionCheck.js")
        self.assertEqual(actions["FormularlyCheckInstalledVersion"]["Target"], "CheckInstalledVersion")
        version_stream = msi_format.encode_stream_name("Binary.FormularlyVersionCheck.js", False)
        self.assertIn(version_stream, package.streams)
        version_text = package.streams[version_stream].decode("ascii")
        for needle in ("CompareVersions", "RelatedProducts", "ProductInfo", "FORMULARLY_BLOCK_NEWER",
                       "FORMULARLY_BLOCK_SAME", "FORMULARLY_INSTALLED_VERSION", "ProductVersion"):
            self.assertIn(needle, version_text)
        self.assertIn("CheckInstalledVersion", version_text)
        self.assertNotIn("FormularlyRemoveData", {row["Action"] for row in package.tables["CustomAction"]
                                                  if row["Action"] == "FormularlyCheckInstalledVersion"})
        self.assertIn("NOT REMOVE", sequence["FormularlyCheckInstalledVersion"]["Condition"])
        self.assertIn("NOT UPGRADINGPRODUCTCODE", sequence["FormularlyCheckInstalledVersion"]["Condition"])
        self.assertLess(sequence["FormularlyCheckInstalledVersion"]["Sequence"], sequence["LaunchConditions"]["Sequence"])
        self.assertIn("FindRelatedProducts", sequence)
        self.assertIn("RemoveExistingProducts", sequence)
        self.assertLess(sequence["FindRelatedProducts"]["Sequence"], sequence["RemoveExistingProducts"]["Sequence"])
        self.assertLess(sequence["InstallValidate"]["Sequence"], sequence["RemoveExistingProducts"]["Sequence"])
        self.assertLess(sequence["RemoveExistingProducts"]["Sequence"], sequence["InstallInitialize"]["Sequence"])
        upgrade = package.tables["Upgrade"]
        self.assertEqual(len(upgrade), 1)
        row = upgrade[0]
        self.assertEqual(row["UpgradeCode"], properties["UpgradeCode"])
        self.assertEqual(row["VersionMax"], ".".join(expected_version().split(".")[:3]))
        self.assertIsNone(row["VersionMin"])
        self.assertIsNone(row["Remove"])
        self.assertEqual(int(row["Attributes"]) & 512, 512)
        self.assertEqual(int(row["Attributes"]) & 2, 0)
        self.assertEqual(row["ActionProperty"], "FORMULARLY_OLDER_PRODUCTS")
        for prop in ("FORMULARLY_OLDER_PRODUCTS", "FORMULARLY_BLOCK_SAME", "FORMULARLY_BLOCK_NEWER", "FORMULARLY_INSTALLED_VERSION"):
            self.assertIn(prop, properties["SecureCustomProperties"].split(";"))
        for prop in ("FORMULARLY_BLOCK_SAME", "FORMULARLY_BLOCK_NEWER", "FORMULARLY_INSTALLED_VERSION"):
            self.assertIn(prop, properties)
        launch = package.tables["LaunchCondition"]
        self.assertIn("VersionNT64 >= 603", [item["Condition"] for item in launch])
        conditions = " ".join(str(item["Condition"]) for item in launch)
        descriptions = " ".join(str(item["Description"]) for item in launch).lower()
        self.assertIn("FORMULARLY_BLOCK_SAME", conditions)
        self.assertIn("FORMULARLY_BLOCK_NEWER", conditions)
        self.assertIn("already installed", descriptions)
        self.assertIn("newer version", descriptions)
        ui_sequence = {item["Action"]: item for item in package.tables["InstallUISequence"]}
        self.assertIn("FormularlyCheckInstalledVersion", ui_sequence)
        self.assertIn("LaunchConditions", ui_sequence)
        self.assertLess(ui_sequence["FormularlyCheckInstalledVersion"]["Sequence"], ui_sequence["LaunchConditions"]["Sequence"])
        # With the full interface the server skips FindRelatedProducts as done on
        # the client, so it must be in the interface sequence too.
        self.assertIn("FindRelatedProducts", ui_sequence)
        # Windows Installer reports VersionNT 603 on Windows 8.1, 10 and 11.
        self.assertIn("VersionNT64 >= 603", [item["Condition"] for item in package.tables["LaunchCondition"]])
        self.assertIn("Icon", package.tables)
        self.assertIn("Binary", package.tables)
        # A stream cell of 0 means "no data" to Windows Installer (error 2612).
        for table_name in ("Binary", "Icon"):
            for row in package.tables[table_name]:
                self.assertEqual(row["Data"], 1, f"{table_name}.{row['Name']} must mark its stream")
        # The Installed apps entry gets the resolved folder, not the text "[INSTALLDIR]".
        properties = {row["Property"]: row["Value"] for row in package.tables["Property"]}
        self.assertNotIn("ARPINSTALLLOCATION", properties)
        self.assertEqual(actions["FormularlySetInstallLocation"]["Type"], 51)
        self.assertEqual(actions["FormularlySetInstallLocation"]["Source"], "ARPINSTALLLOCATION")
        self.assertEqual(actions["FormularlySetInstallLocation"]["Target"], "[INSTALLDIR]")
        self.assertLess(sequence["CostFinalize"]["Sequence"], sequence["FormularlySetInstallLocation"]["Sequence"])
        self.assertLess(sequence["FormularlySetInstallLocation"]["Sequence"], sequence["InstallValidate"]["Sequence"])
        self.assertIn("Media", package.tables)
        self.assertEqual(package.tables["Media"][0]["Cabinet"], "#Formularly.cab")

    def test_msi_registry_table_matches_machine_wide_script_plan(self):
        if not PWSH:
            self.skipTest("PowerShell is not installed")
        # Both sides get the same console launcher; otherwise the script plan
        # picks up a real formularly-console.exe from a build folder while the
        # package has none.
        console = self.dir / "formularly-console.exe"
        console.write_bytes(pe_executable(subsystem=3, marker=b"formularly console fixture"))
        plan_result = run_pwsh([
            "-File", str(INSTALL), "-SourceDir", str(ROOT), "-Binary", str(self.binary),
            "-ConsoleBinary", str(console),
            "-InstallDir", "C:\\Program Files\\Formularly", "-DryRun", "-MachineWide",
        ])
        self.assertEqual(plan_result.returncode, 0, plan_result.stderr)
        plan = json.loads(plan_result.stdout)
        plan_registry = sorted((entry["Key"], entry["Name"], entry["Value"]) for entry in plan["registry"])
        msi_bytes, metadata, _ = self.build(install_dir=plan["installDir"], console_binary=console)
        package = msi_format.read_msi(msi_bytes)
        raw_msi_registry = [
            ("HKLM:\\" + str(row["Key"]), row["Name"] or "", row["Value"] if row["Value"] is not None else "")
            for row in package.tables["Registry"]
        ]
        install_dir = plan["installDir"].rstrip("\\/")
        # Every value that names the executable must use Windows Installer's
        # formatted [INSTALLDIR] token, and expanding it must match the literal
        # machine-wide script plan exactly.
        for _, _, value in raw_msi_registry:
            if "formularly.exe" in value.lower():
                self.assertIn("[INSTALLDIR]", value)
        msi_registry = sorted(
            (key, name, expand_installdir(value, install_dir))
            for key, name, value in raw_msi_registry
        )
        self.assertEqual(msi_registry, plan_registry)
        self.assertEqual(metadata["registryValues"], len(plan_registry))
        msi_files = {str(row["FileName"]).split("|")[-1].lower() for row in package.tables["File"]}
        self.assertIn("formularly.exe", msi_files)
        plan_targets = {str(entry["To"]).replace("\\", "/") for entry in plan["files"]}
        norm_install = plan["installDir"].replace("\\", "/").rstrip("/")
        for target in plan_targets:
            relative = target[len(norm_install):].lstrip("/")
            if relative and "." in relative.rsplit("/", 1)[-1]:
                self.assertIn(relative.rsplit("/", 1)[-1].lower(), msi_files, target)

    def test_msi_registry_and_shortcuts_follow_install_dir_override(self):
        custom = r"D:\Apps\Formularly"
        msi_bytes, metadata, _ = self.build(install_dir=custom)
        self.assertEqual(metadata["installDir"], custom)
        package = msi_format.read_msi(msi_bytes)
        report = msi_format.validate_msi(msi_bytes)
        self.assertTrue(report["ok"], report["problems"])
        properties = {row["Property"]: row["Value"] for row in package.tables["Property"]}
        self.assertEqual(properties["INSTALLDIR"], custom)
        directories = {row["Directory"]: row for row in package.tables["Directory"]}
        self.assertEqual(directories["INSTALLDIR"]["Directory_Parent"], "ProgramFiles64Folder")
        for row in package.tables["Registry"]:
            value = str(row.get("Value") or "")
            if "formularly.exe" in value.lower():
                self.assertIn("[INSTALLDIR]", value)
                self.assertNotIn(custom, value)
                self.assertNotIn("C:\\Program Files", value)
                resolved = expand_installdir(value, custom)
                self.assertIn(custom + "\\formularly.exe", resolved)
                self.assertNotIn(custom + "\\\\", resolved)
        shortcuts = {row["Shortcut"]: row for row in package.tables["Shortcut"]}
        for row in shortcuts.values():
            self.assertTrue(str(row["Target"]).startswith("[#"))
            self.assertEqual(row["WkDir"], "INSTALLDIR")
        # A plan with a literal custom install folder is rewritten to the
        # formatted token too, so build_msi.py --plan cannot reintroduce the
        # hard-coded path.
        plan = {
            "scope": "machine",
            "version": expected_version(),
            "installDir": custom,
            "registry": build_msi.registry_entries_for(custom, formatted=False),
        }
        plan_path = self.dir / "install-plan.json"
        plan_path.write_text(json.dumps(plan), encoding="utf-8")
        entries, plan_version, plan_install = build_msi.load_plan_registry(plan_path)
        self.assertEqual(plan_version, expected_version())
        self.assertEqual(plan_install, custom)
        msi_bytes, _, _ = self.build(install_dir=plan_install, plan_registry=entries)
        package = msi_format.read_msi(msi_bytes)
        self.assertTrue(msi_format.validate_msi(msi_bytes)["ok"])
        for row in package.tables["Registry"]:
            value = str(row.get("Value") or "")
            if "formularly.exe" in value.lower():
                self.assertIn("[INSTALLDIR]", value)
                self.assertNotIn(custom, value)
        expanded = sorted(
            ("HKLM:\\" + str(row["Key"]), row["Name"] or "", expand_installdir(str(row["Value"] or ""), custom))
            for row in package.tables["Registry"]
        )
        expected_plan = sorted((entry["Key"], entry["Name"], entry["Value"]) for entry in plan["registry"])
        self.assertEqual(expanded, expected_plan)

    def test_msi_build_refuses_linux_elf_executables(self):
        linux_binary = self.dir / "formularly"
        linux_binary.write_bytes(b"\x7fELF\x02\x01\x01" + b"\x00" * 57)
        with self.assertRaises(ValueError) as caught:
            self.build(binary=linux_binary)
        message = str(caught.exception)
        self.assertIn("formularly.exe", message)
        self.assertIn("Linux ELF", message)
        self.assertIn("Windows", message)

        self.binary.write_bytes(pe_executable())
        linux_desktop = self.dir / "formularly-desktop"
        linux_desktop.write_bytes(b"\x7fELF\x02\x01\x01" + b"\x00" * 57)
        with self.assertRaises(ValueError) as caught:
            self.build(desktop_binary=linux_desktop)
        self.assertIn("formularly-desktop.exe", str(caught.exception))
        self.assertIn("Linux ELF", str(caught.exception))

        self.desktop.write_bytes(pe_executable())
        linux_console = self.dir / "formularly-console"
        linux_console.write_bytes(b"\x7fELF\x02\x01\x01" + b"\x00" * 57)
        with self.assertRaises(ValueError) as caught:
            self.build(console_binary=linux_console)
        self.assertIn("console launcher", str(caught.exception))
        self.assertIn("Linux ELF", str(caught.exception))

    def test_msi_build_refuses_non_pe_files(self):
        cases = (
            ("script", b"#!/bin/sh\necho formularly\n", "script"),
            ("empty", b"", "Windows PE"),
            ("mz-only", b"MZ not a PE file" + b"\x00" * 64, "Windows PE"),
            ("mach-o", b"\xcf\xfa\xed\xfe" + b"\x00" * 64, "Windows PE"),
            ("pe-offset", b"MZ" + b"\x00" * 58 + b"\xff\xff\xff\x7f" + b"\x00" * 16, "Windows PE"),
        )
        for name, data, expected in cases:
            with self.subTest(name=name):
                bad = self.dir / f"bad-{name}.exe"
                bad.write_bytes(data)
                with self.assertRaises(ValueError) as caught:
                    self.build(binary=bad)
                self.assertIn(expected, str(caught.exception))

    def test_msi_build_refuses_wrong_architecture_and_32_bit_programs(self):
        arm_binary = self.dir / "formularly-arm64.exe"
        arm_binary.write_bytes(pe_executable(machine=0xAA64, marker=b"arm64"))
        with self.assertRaises(ValueError) as caught:
            self.build(binary=arm_binary)
        self.assertIn("built for arm64, not x64", str(caught.exception))

        with self.assertRaises(ValueError) as caught:
            self.build(platform="arm64")
        self.assertIn("built for x64, not arm64", str(caught.exception))

        pe32 = self.dir / "formularly-32.exe"
        pe32.write_bytes(pe_executable(magic=0x10B, machine=0x014C, marker=b"pe32"))
        with self.assertRaises(ValueError) as caught:
            self.build(binary=pe32)
        self.assertIn("32-bit Windows executable", str(caught.exception))

    def test_msi_build_accepts_matching_windows_executables_including_console(self):
        arm_binary = self.dir / "formularly-arm64.exe"
        arm_desktop = self.dir / "formularly-desktop-arm64.exe"
        arm_window = self.dir / "formularly-window-arm64.exe"
        arm_binary.write_bytes(pe_executable(machine=0xAA64, marker=b"arm64 binary"))
        arm_desktop.write_bytes(pe_executable(machine=0xAA64, marker=b"arm64 desktop"))
        arm_window.write_bytes(pe_executable(machine=0xAA64, marker=b"arm64 window host"))
        msi_bytes, metadata, expected_files = self.build(
            binary=arm_binary, desktop_binary=arm_desktop, window_binary=arm_window, platform="arm64",
        )
        self.assertEqual(metadata["platform"], "arm64")
        report = msi_format.validate_msi(msi_bytes, expected_files=expected_files)
        self.assertTrue(report["ok"], report["problems"])
        self.assertEqual(report["summary"]["template"], "arm64;1033")

        console = self.dir / "formularly-console.exe"
        console.write_bytes(pe_executable(subsystem=3, marker=b"console fixture"))
        msi_bytes, _, expected_files = self.build(console_binary=console)
        self.assertTrue(msi_format.validate_msi(msi_bytes, expected_files=expected_files)["ok"])
        package = msi_format.read_msi(msi_bytes)
        names = {str(row["FileName"]).split("|")[-1].lower() for row in package.tables["File"]}
        self.assertIn("formularly.com", names)

    def test_build_msi_cli_refuses_non_windows_executable_without_output(self):
        linux_binary = self.dir / "formularly.exe"
        linux_binary.write_bytes(b"\x7fELF\x02\x01\x01" + b"\x00" * 57)
        output = self.dir / "out" / "Formularly.msi"
        result = subprocess.run(
            [
                sys.executable, str(BUILD_MSI),
                "--source-dir", str(self.source),
                "--binary", str(linux_binary),
                "--output", str(output),
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Linux ELF", result.stderr)
        self.assertIn("Windows", result.stderr)
        self.assertFalse(output.exists(), "a refused package must not leave an MSI behind")

    def test_msi_is_deterministic_and_package_code_tracks_payload(self):
        first, first_meta, _ = self.build()
        second, second_meta, _ = self.build()
        self.assertEqual(first, second)
        self.assertEqual(first_meta["packageCode"], second_meta["packageCode"])
        self.binary.write_bytes(pe_executable(marker=b"changed executable"))
        third, third_meta, _ = self.build()
        self.assertNotEqual(first, third)
        self.assertNotEqual(first_meta["packageCode"], third_meta["packageCode"])
        self.assertEqual(first_meta["productCode"], third_meta["productCode"])

    def test_msi_validator_rejects_mismatched_payload(self):
        msi_bytes, _, expected = self.build()
        changed = dict(expected)
        key = next(iter(changed))
        changed[key] = changed[key] + b"x"
        report = msi_format.validate_msi(msi_bytes, expected_files=changed)
        self.assertFalse(report["ok"])
        self.assertTrue(any("payload" in problem or "FileSize" in problem for problem in report["problems"]))

    def test_package_code_tracks_the_uninstall_helper_dll(self):
        first, first_meta, _ = self.build()
        self.remove_data.write_bytes(b"MZ changed uninstall helper DLL\n")
        second, second_meta, _ = self.build()
        self.assertNotEqual(first, second)
        self.assertNotEqual(first_meta["packageCode"], second_meta["packageCode"])
        self.assertEqual(first_meta["productCode"], second_meta["productCode"])
        self.assertEqual(second_meta["removeDataBinarySha256"], hashlib.sha256(self.remove_data.read_bytes()).hexdigest())

    def test_build_package_requires_the_uninstall_helper_dll(self):
        with self.assertRaises(FileNotFoundError) as caught:
            build_msi.build_package(
                source_root=self.source,
                binary=self.binary,
                desktop_binary=self.desktop,
                version=expected_version(),
            )
        self.assertIn("formularly_uninstall_ca.dll", str(caught.exception))
        self.assertIn("formularly-uninstall-ca", str(caught.exception))
        with self.assertRaises(FileNotFoundError) as caught:
            build_msi.build_package(
                source_root=self.source,
                binary=self.binary,
                desktop_binary=self.desktop,
                version=expected_version(),
                remove_data_binary=self.dir / "missing.dll",
            )
        self.assertIn("uninstall helper DLL not found", str(caught.exception))

    def test_msi_validator_rejects_bad_remove_data_action_rows(self):
        msi_bytes, _, _ = self.build()
        package = msi_format.read_msi(msi_bytes)

        def copy_tables():
            return {
                name: [dict(row) for row in rows]
                for name, rows in package.tables.items()
                if name not in ("_Tables", "_Columns")
            }

        self.assertEqual(msi_format.validate_remove_data_action(copy_tables(), package.streams), [])

        tables = copy_tables()
        action = next(row for row in tables["CustomAction"] if row["Action"] == msi_format.REMOVE_DATA_ACTION)
        action["Type"] = msi_format.CUSTOM_ACTION_TYPE_DLL
        problems = msi_format.validate_remove_data_action(tables, package.streams)
        self.assertTrue(any("deferred" in problem for problem in problems), problems)

        tables = copy_tables()
        action = next(row for row in tables["CustomAction"] if row["Action"] == msi_format.REMOVE_DATA_ACTION)
        action["Type"] = msi_format.CUSTOM_ACTION_TYPE_DLL | msi_format.CUSTOM_ACTION_IN_SCRIPT | msi_format.CUSTOM_ACTION_NO_IMPERSONATE
        problems = msi_format.validate_remove_data_action(tables, package.streams)
        self.assertTrue(any("NoImpersonate" in problem for problem in problems), problems)

        tables = copy_tables()
        action = next(row for row in tables["CustomAction"] if row["Action"] == msi_format.REMOVE_DATA_ACTION)
        action["Type"] = msi_format.CUSTOM_ACTION_TYPE_JSCRIPT | msi_format.CUSTOM_ACTION_IN_SCRIPT
        problems = msi_format.validate_remove_data_action(tables, package.streams)
        self.assertTrue(any("DLL custom action" in problem for problem in problems), problems)

        tables = copy_tables()
        tables["CustomAction"] = [
            row for row in tables["CustomAction"] if row["Action"] != msi_format.REMOVE_DATA_SET_DATA_ACTION
        ]
        problems = msi_format.validate_remove_data_action(tables, package.streams)
        self.assertTrue(any("type 51" in problem for problem in problems), problems)

        tables = copy_tables()
        setter = next(row for row in tables["CustomAction"] if row["Action"] == msi_format.REMOVE_DATA_SET_DATA_ACTION)
        setter["Target"] = "base=[LocalAppDataFolder]"
        problems = msi_format.validate_remove_data_action(tables, package.streams)
        self.assertTrue(any("[UILevel]" in problem for problem in problems), problems)

        tables = copy_tables()
        sequence_row = next(row for row in tables["InstallExecuteSequence"] if row["Action"] == msi_format.REMOVE_DATA_ACTION)
        sequence_row["Sequence"] = 3400
        problems = msi_format.validate_remove_data_action(tables, package.streams)
        self.assertTrue(any("after RemoveFiles" in problem for problem in problems), problems)

        tables = copy_tables()
        sequence_row = next(row for row in tables["InstallExecuteSequence"] if row["Action"] == msi_format.REMOVE_DATA_ACTION)
        sequence_row["Condition"] = None
        problems = msi_format.validate_remove_data_action(tables, package.streams)
        self.assertTrue(any("condition" in problem for problem in problems), problems)

        tables = copy_tables()
        sequence_row = next(row for row in tables["InstallExecuteSequence"] if row["Action"] == msi_format.REMOVE_DATA_ACTION)
        sequence_row["Condition"] = 'NOT REMOVE AND UPGRADINGPRODUCTCODE'
        problems = msi_format.validate_remove_data_action(tables, package.streams)
        self.assertTrue(any("condition" in problem for problem in problems), problems)

        tables = copy_tables()
        sequence_row = next(row for row in tables["InstallExecuteSequence"] if row["Action"] == msi_format.REMOVE_DATA_ACTION)
        sequence_row["Condition"] = 'remove="ALL" AND NOT upgradingproductcode'
        problems = msi_format.validate_remove_data_action(tables, package.streams)
        self.assertTrue(any("condition" in problem for problem in problems), problems)

        tables = copy_tables()
        sequence_row = next(row for row in tables["InstallExecuteSequence"] if row["Action"] == msi_format.REMOVE_DATA_ACTION)
        sequence_row["Condition"] = 'REMOVE="all" AND NOT UPGRADINGPRODUCTCODE'
        problems = msi_format.validate_remove_data_action(tables, package.streams)
        self.assertTrue(any("condition" in problem for problem in problems), problems)

        tables = copy_tables()
        sequence_row = next(row for row in tables["InstallExecuteSequence"] if row["Action"] == msi_format.REMOVE_DATA_SET_DATA_ACTION)
        sequence_row["Condition"] = 'NOT REMOVE AND UPGRADINGPRODUCTCODE'
        problems = msi_format.validate_remove_data_action(tables, package.streams)
        self.assertTrue(any("condition" in problem for problem in problems), problems)

        tables = copy_tables()
        setter = next(row for row in tables["CustomAction"] if row["Action"] == msi_format.REMOVE_DATA_SET_DATA_ACTION)
        setter["Target"] = "base=[LocalAppDataFolder];ui=[UILevel]"
        problems = msi_format.validate_remove_data_action(tables, package.streams)
        self.assertTrue(any("Formularly" in problem for problem in problems), problems)

        tables = copy_tables()
        streams = dict(package.streams)
        streams.pop(msi_format.encode_stream_name("Binary." + msi_format.REMOVE_DATA_BINARY, False))
        problems = msi_format.validate_remove_data_action(tables, streams)
        self.assertTrue(any("Binary payload stream" in problem for problem in problems), problems)

    def test_msi_closes_a_running_formularly_before_files_are_checked(self):
        msi_bytes, _, _ = self.build()
        package = msi_format.read_msi(msi_bytes)
        actions = {row["Action"]: row for row in package.tables["CustomAction"]}
        sequence = {row["Action"]: row for row in package.tables["InstallExecuteSequence"]}
        ui_actions = {row["Action"] for row in package.tables["InstallUISequence"]}
        action = actions[msi_format.CLOSE_RUNNING_ACTION]
        self.assertEqual(action["Type"], msi_format.CUSTOM_ACTION_TYPE_DLL | msi_format.CUSTOM_ACTION_CONTINUE)
        self.assertEqual(action["Source"], msi_format.REMOVE_DATA_BINARY)
        self.assertEqual(action["Target"], "FormularlyCloseRunning")
        position = sequence[msi_format.CLOSE_RUNNING_ACTION]
        self.assertIn(position["Condition"], (None, ""))
        self.assertLess(sequence["CostFinalize"]["Sequence"], position["Sequence"])
        self.assertLess(sequence["FindRelatedProducts"]["Sequence"], position["Sequence"])
        self.assertLess(position["Sequence"], sequence["InstallValidate"]["Sequence"])
        self.assertLess(position["Sequence"], sequence["RemoveExistingProducts"]["Sequence"])
        self.assertNotIn(msi_format.CLOSE_RUNNING_ACTION, ui_actions)

        def copy_tables():
            return {
                name: [dict(row) for row in rows]
                for name, rows in package.tables.items()
                if name not in ("_Tables", "_Columns")
            }

        self.assertEqual(msi_format.validate_close_running_action(copy_tables(), package.streams), [])
        cases = [
            ("Type", msi_format.CUSTOM_ACTION_TYPE_DLL, "never stop the installation"),
            ("Type", msi_format.CLOSE_RUNNING_TYPE | msi_format.CUSTOM_ACTION_IN_SCRIPT, "immediate"),
            ("Type", msi_format.CUSTOM_ACTION_TYPE_JSCRIPT | msi_format.CUSTOM_ACTION_CONTINUE, "DLL custom action"),
            ("Target", "FormularlyRemoveData", "entry point"),
            ("Source", "Other.dll", "Binary row"),
        ]
        for column, value, needle in cases:
            tables = copy_tables()
            row = next(row for row in tables["CustomAction"] if row["Action"] == msi_format.CLOSE_RUNNING_ACTION)
            row[column] = value
            problems = msi_format.validate_close_running_action(tables, package.streams)
            self.assertTrue(any(needle in problem for problem in problems), (column, value, problems))
        for column, value, needle in (
            ("Sequence", 1450, "before InstallValidate"),
            ("Sequence", 120, "after FindRelatedProducts"),
            ("Condition", "NOT REMOVE", "no condition"),
        ):
            tables = copy_tables()
            row = next(row for row in tables["InstallExecuteSequence"] if row["Action"] == msi_format.CLOSE_RUNNING_ACTION)
            row[column] = value
            problems = msi_format.validate_close_running_action(tables, package.streams)
            self.assertTrue(any(needle in problem for problem in problems), (column, value, problems))
        tables = copy_tables()
        tables["InstallExecuteSequence"] = [
            row for row in tables["InstallExecuteSequence"] if row["Action"] != msi_format.CLOSE_RUNNING_ACTION
        ]
        problems = msi_format.validate_close_running_action(tables, package.streams)
        self.assertTrue(any("not in InstallExecuteSequence" in problem for problem in problems), problems)
        rust = (ROOT / "native" / "crates" / "formularly-uninstall-ca" / "src" / "lib.rs").read_text(encoding="utf-8")
        self.assertIn('pub extern "system" fn FormularlyCloseRunning', rust)
        self.assertIn('pub const OLDER_PRODUCTS_PROPERTY: &str = "FORMULARLY_OLDER_PRODUCTS";', rust)
        build_text = BUILD_MSI.read_text(encoding="utf-8")
        self.assertIn('UPGRADE_DETECT_PROPERTY = "FORMULARLY_OLDER_PRODUCTS"', build_text)

    def test_remove_data_helper_and_script_uninstaller_match(self):
        rust = (ROOT / "native" / "crates" / "formularly-uninstall-ca" / "src" / "lib.rs").read_text(encoding="utf-8")
        common = COMMON.read_text(encoding="utf-8")
        uninstall = UNINSTALL.read_text(encoding="utf-8")
        build_text = BUILD_MSI.read_text(encoding="utf-8")
        format_text = (WIN / "msi_format.py").read_text(encoding="utf-8")
        self.assertIn('pub const DATA_FOLDERS: [&str; 3] = ["ole", "runtime", "certificates"];', rust)
        self.assertIn("return @('ole', 'runtime', 'certificates')", common)
        self.assertIn("pub const DEFAULT_ATTEMPTS: u32 = 6;", rust)
        self.assertIn("pub const DEFAULT_RETRY_DELAY_MILLIS: u64 = 250;", rust)
        self.assertIn("[int]$Attempts = 6", common)
        self.assertIn("[int]$RetryDelayMilliseconds = 250", common)
        for phrase in ("Refusing to remove", "own data folder", "link or junction", "filesystem root"):
            self.assertIn(phrase, rust)
            self.assertIn(phrase, common)
        self.assertIn("Keep this data?", rust)
        self.assertIn("Yes = keep data", rust)
        self.assertIn("No = remove data", rust)
        self.assertIn("Cancel = keep data", rust)
        self.assertIn("Keep Formularly local data", uninstall)
        self.assertIn("^(?i)n(o)?$", uninstall)
        self.assertIn("data kept by the user", rust)
        self.assertIn("all requested local data was removed and verified", rust)
        self.assertIn("Formularly could not remove some of its local data", rust)
        self.assertIn("Close Formularly and try again, or delete these folders yourself.", rust)
        self.assertIn("Close Formularly and try again, or delete the folder yourself.", common)
        self.assertIn("base=[LocalAppDataFolder]Formularly;ui=[UILevel]", format_text)
        self.assertIn('REMOVE_DATA_CONDITION = \'REMOVE="ALL" AND NOT UPGRADINGPRODUCTCODE\'', format_text)
        self.assertNotIn("UNINSTALL_SCRIPT", build_text)
        self.assertNotIn("FormularlyUninstall.js", build_text)
        self.assertIn("formularly_uninstall_ca.dll", build_text)
        # The DLL entry point and the Windows Installer DLL export name match.
        self.assertIn("pub extern \"system\" fn FormularlyRemoveData", rust)
        self.assertIn('REMOVE_DATA_ENTRY_POINT = "FormularlyRemoveData"', format_text)
        # Windows-specific calls stay inside the deferred custom action DLL.
        for needle in ("MsiGetPropertyW", "MsiProcessMessage", "CustomActionData", "INSTALLMESSAGE_USER", "MB_YESNOCANCEL"):
            self.assertIn(needle, rust)

    def test_build_installer_reports_a_missing_helper_dll(self):
        if not PWSH:
            self.skipTest("PowerShell is not installed")
        result = run_pwsh([
            "-File", str(BUILD_INSTALLER),
            "-SourceDir", str(self.source),
            "-Binary", str(self.binary),
            "-DesktopBinary", str(self.desktop),
            "-DryRun",
        ])
        self.assertNotEqual(result.returncode, 0)
        combined = result.stdout + result.stderr
        self.assertIn("formularly_uninstall_ca.dll", combined)
        self.assertIn("formularly-uninstall-ca", combined)

    def test_build_msi_cli_dry_run_prints_valid_summary(self):
        output = self.dir / "out" / "Formularly.msi"
        result = subprocess.run(
            [
                sys.executable, str(BUILD_MSI),
                "--source-dir", str(self.source),
                "--binary", str(self.binary),
                "--desktop-binary", str(self.desktop),
                "--remove-data-binary", str(self.remove_data),
                "--output", str(output),
                "--dry-run",
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        summary = json.loads(result.stdout)
        self.assertTrue(summary["ok"])
        self.assertTrue(summary["dryRun"])
        self.assertFalse(output.exists())
        self.assertEqual(summary["version"], expected_version())
        self.assertEqual(summary["registryValues"], 56)
        self.assertEqual(summary["shortcutCount"], 2)
        self.assertEqual(summary["removeDataBinary"], "formularly_uninstall_ca.dll")
        self.assertEqual(summary["removeDataBinarySize"], len(self.remove_data.read_bytes()))

    def test_build_installer_dry_run_and_signing_hook(self):
        if not PWSH:
            self.skipTest("PowerShell is not installed")
        result = run_pwsh([
            "-File", str(BUILD_INSTALLER),
            "-SourceDir", str(self.source),
            "-Binary", str(self.binary),
            "-DesktopBinary", str(self.desktop),
            "-RemoveDataBinary", str(self.remove_data),
            "-DryRun",
        ])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        summary = json.loads(result.stdout)
        self.assertTrue(summary["ok"])
        self.assertTrue(summary["dryRun"])
        self.assertFalse(summary["signed"])
        self.assertFalse(summary["signing"]["certificateConfigured"])
        self.assertFalse(summary["signing"]["requested"])

        sign_text = SIGN_INSTALLER.read_text(encoding="utf-8")
        build_text = BUILD_INSTALLER.read_text(encoding="utf-8")
        for needle in ("signtool.exe", "SHA256", "CertificateThumbprint", "PfxPath", "DryRun",
                       "verify", "/pa", "/v", "verifiedFiles", "TimestampUrl"):
            self.assertIn(needle, sign_text)
        self.assertIn("sign_installer.ps1", build_text)
        self.assertIn("build_msi.py", build_text)
        self.assertIn("No code-signing certificate", build_text)
        # -Sign implies signing the supplied binaries before the MSI; -SignBinaries
        # is still accepted for compatibility.
        self.assertIn("$Sign -or $SignBinaries", build_text)
        self.assertIn("if ($resolvedBinary) { $toSign += $resolvedBinary }", build_text)
        self.assertIn("Signing the executables failed", build_text)

        # Planning with -Sign never calls signtool and never reports a signature.
        signed_plan = run_pwsh([
            "-File", str(BUILD_INSTALLER),
            "-SourceDir", str(self.source),
            "-Binary", str(self.binary),
            "-DesktopBinary", str(self.desktop),
            "-RemoveDataBinary", str(self.remove_data),
            "-DryRun", "-Sign", "-CertificateThumbprint", "0123456789ABCDEF0123456789ABCDEF01234567",
        ])
        self.assertEqual(signed_plan.returncode, 0, signed_plan.stdout + signed_plan.stderr)
        signed_summary = json.loads(signed_plan.stdout)
        self.assertTrue(signed_summary["signing"]["requested"])
        self.assertTrue(signed_summary["signing"]["binariesRequested"])
        self.assertTrue(signed_summary["signing"]["certificateConfigured"])
        self.assertFalse(signed_summary["signing"]["signed"])
        self.assertFalse(signed_summary["signed"])

        msi_bytes, _, _ = self.build()
        msi_path = self.dir / "Formularly.msi"
        msi_path.write_bytes(msi_bytes)
        fake_signtool = self.dir / "signtool.exe"
        fake_signtool.write_bytes(b"MZ fake signtool")
        plan = run_pwsh([
            "-Command",
            "& " + ps_quote(str(SIGN_INSTALLER))
            + " -Path @(" + ps_quote(str(msi_path)) + ", " + ps_quote(str(self.binary)) + ")"
            + " -DryRun -Signtool " + ps_quote(str(fake_signtool)),
        ])
        self.assertEqual(plan.returncode, 0, plan.stdout + plan.stderr)
        report = json.loads(plan.stdout)
        self.assertFalse(report["signed"])
        self.assertFalse(report["certificateConfigured"])
        self.assertEqual(report["files"], [str(msi_path.resolve()), str(self.binary.resolve())])
        self.assertEqual(report["signtool"], str(fake_signtool.resolve()))
        self.assertEqual(report["verifiedFiles"], [])

        # Use a temporary PFX only for this test, then delete it: no
        # certificate is stored in the repository.
        pfx = self.dir / "temporary-test.pfx"
        pfx.write_bytes(b"temporary pfx placeholder, deleted after the test")
        pfx_plan = run_pwsh([
            "-File", str(SIGN_INSTALLER),
            "-Path", str(msi_path), "-DryRun", "-PfxPath", str(pfx), "-TimestampUrl", "",
        ])
        self.assertEqual(pfx_plan.returncode, 0, pfx_plan.stdout + pfx_plan.stderr)
        pfx_report = json.loads(pfx_plan.stdout)
        self.assertTrue(pfx_report["certificateConfigured"])
        self.assertEqual(pfx_report["certificateKind"], "pfx")
        self.assertEqual(pfx_report["files"], [str(msi_path.resolve())])
        self.assertEqual(pfx_report["timestampUrl"], "")
        self.assertFalse(pfx_report["signed"])
        pfx.unlink()

        if shutil.which("openssl"):
            real_pfx = self.dir / "generated-test.pfx"
            key = self.dir / "generated-test.key"
            cert = self.dir / "generated-test.crt"
            subprocess.run([
                shutil.which("openssl"), "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-keyout", str(key), "-out", str(cert), "-days", "1", "-subj", "/CN=Formularly Test",
            ], check=True, capture_output=True)
            subprocess.run([
                shutil.which("openssl"), "pkcs12", "-export", "-out", str(real_pfx),
                "-inkey", str(key), "-in", str(cert), "-passout", "pass:test-only",
            ], check=True, capture_output=True)
            cert_plan = run_pwsh([
                "-File", str(BUILD_INSTALLER),
                "-SourceDir", str(self.source), "-Binary", str(self.binary),
                "-RemoveDataBinary", str(self.remove_data),
                "-DryRun", "-Sign", "-PfxPath", str(real_pfx), "-PfxPassword", "test-only",
            ])
            self.assertEqual(cert_plan.returncode, 0, cert_plan.stdout + cert_plan.stderr)
            cert_summary = json.loads(cert_plan.stdout)
            self.assertTrue(cert_summary["signing"]["certificateConfigured"])
            self.assertTrue(cert_summary["signing"]["requested"])
            self.assertFalse(cert_summary["signed"])
            for path in (real_pfx, key, cert):
                path.unlink()
        # No certificate is kept in the source tree (tests and docs never
        # contain a PFX, P12, P7B, CER or KEY file).
        forbidden = (".pfx", ".p12", ".pvk", ".cer", ".crt", ".key")
        for folder in (ROOT / "scripts", ROOT / "packaging", ROOT / "native", ROOT / "docs"):
            for path in folder.rglob("*"):
                if path.is_file() and path.suffix.lower() in forbidden:
                    self.fail(f"certificate material must not be stored in the repository: {path}")

        refused = run_pwsh(["-File", str(BUILD_INSTALLER), "-SourceDir", str(self.source), "-Binary", str(self.binary), "-Sign"])
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("certificate", (refused.stdout + refused.stderr).lower())
        self.assertFalse((self.dir / "Formularly.msi").with_name("Formularly-" + expected_version() + "-win-x64.msi").exists())
        missing = run_pwsh(["-File", str(SIGN_INSTALLER), "-Path", str(self.dir / "missing.msi"), "-DryRun"])
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("not found", (missing.stdout + missing.stderr).lower())

    @unittest.skipUnless(os.name == "nt" and PWSH and os.environ.get("FORMULARLY_TEST_SIGNING") == "1",
                         "opt-in Windows signing test (set FORMULARLY_TEST_SIGNING=1 on Windows with signtool)")
    def test_temporary_certificate_signs_binary_and_msi_end_to_end(self):
        # Creates a temporary self-signed code-signing certificate, signs a
        # copy of notepad.exe and the generated MSI, verifies both signatures,
        # then removes the certificate and all temporary files.
        msi_bytes, _, _ = self.build()
        msi_path = self.dir / "Formularly-sign-test.msi"
        msi_path.write_bytes(msi_bytes)
        notepad = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "notepad.exe"
        if not notepad.is_file():
            self.skipTest("notepad.exe is not available")
        binary = self.dir / "signed-notepad.exe"
        shutil.copy2(notepad, binary)
        pfx = self.dir / "temporary-signing.pfx"
        cer = self.dir / "temporary-signing.cer"
        password = "FormularlyTestOnly-1"
        script = "\n".join([
            "$ErrorActionPreference = 'Stop'",
            "$cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject 'CN=Formularly Test Signing' "
            "-CertStoreLocation 'Cert:/CurrentUser/My' -KeyExportPolicy Exportable -NotAfter (Get-Date).AddDays(1)",
            "$pwd = ConvertTo-SecureString -String " + ps_quote(password) + " -Force -AsPlainText",
            "Export-PfxCertificate -Cert $cert -FilePath " + ps_quote(str(pfx)) + " -Password $pwd | Out-Null",
            "Export-Certificate -Cert $cert -FilePath " + ps_quote(str(cer)) + " | Out-Null",
            "Write-Output $cert.Thumbprint",
        ])
        created = run_pwsh(["-Command", script])
        if created.returncode != 0:
            self.skipTest("could not create a temporary signing certificate: " + created.stderr)
        thumbprint = created.stdout.strip().splitlines()[-1].strip()
        try:
            trust = subprocess.run(["certutil.exe", "-user", "-f", "-addstore", "Root", str(cer)],
                                   capture_output=True, text=True)
            if trust.returncode != 0:
                self.skipTest("could not trust the temporary certificate: " + trust.stderr)
            signed = run_pwsh([
                "-Command",
                "& " + ps_quote(str(SIGN_INSTALLER))
                + " -Path @(" + ps_quote(str(binary)) + ", " + ps_quote(str(msi_path)) + ")"
                + " -PfxPath " + ps_quote(str(pfx)) + " -PfxPassword " + ps_quote(password)
                + " -TimestampUrl ''",
            ])
            self.assertEqual(signed.returncode, 0, signed.stdout + signed.stderr)
            report = json.loads(signed.stdout)
            self.assertTrue(report["signed"])
            self.assertEqual(report["verifiedFiles"], [str(binary.resolve()), str(msi_path.resolve())])
        finally:
            subprocess.run(["certutil.exe", "-user", "-delstore", "Root", thumbprint], capture_output=True)
            cleanup = run_pwsh(["-Command",
                "Remove-Item -LiteralPath ('Cert:/CurrentUser/My/' + " + ps_quote(thumbprint) + ") -Force -ErrorAction SilentlyContinue"])
            self.assertEqual(cleanup.returncode, 0, cleanup.stderr)
            for path in (pfx, cer, binary):
                if path.exists():
                    path.unlink()

    def test_installer_docs_are_consistent(self):
        install_doc = (ROOT / "docs" / "INSTALL.md").read_text(encoding="utf-8")
        windows_doc = (WIN / "README.md").read_text(encoding="utf-8")
        trouble = (ROOT / "docs" / "TROUBLESHOOTING.md").read_text(encoding="utf-8")
        limitations = (ROOT / "docs" / "LIMITATIONS.md").read_text(encoding="utf-8")
        for text in (install_doc, windows_doc):
            for needle in (
                "build_installer.ps1", "build_msi.py", "sign_installer.ps1",
                "check-ole.ps1", "ProgramFiles", "Installed apps", "formularly.exe",
            ):
                self.assertIn(needle, text)
        for text in (install_doc, windows_doc, trouble, limitations):
            self.assertNotIn("because Windows redirects only", text)
        self.assertIn("MSI", limitations)
        self.assertIn("build_installer.ps1", trouble)
        self.assertIn("Installed apps", trouble)
        self.assertIn("Formularly's own application window", install_doc)
        self.assertIn("formularly-window", install_doc)
        self.assertNotIn("Chromium app window", install_doc)
        self.assertIn("certificate", install_doc.lower())
        self.assertNotIn("Formularly-" + expected_version() + "-win-x64.exe", install_doc)


class WindowsTargetCheckTests(unittest.TestCase):
    """The Windows-only Rust sources compile for a Windows target."""

    SCRIPT = WIN / "check-target.sh"

    def _bash(self):
        bash = shutil.which("bash")
        if not bash:
            self.skipTest("bash is not installed")
        return bash

    def test_script_is_executable_and_valid_bash(self):
        self.assertTrue(self.SCRIPT.is_file(), self.SCRIPT)
        if os.name == "posix":
            self.assertTrue(os.access(self.SCRIPT, os.X_OK), "check-target.sh must be executable")
        result = subprocess.run(
            [self._bash(), "-n", str(self.SCRIPT)], capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_script_reports_a_missing_windows_target(self):
        bash = self._bash()
        with tempfile.TemporaryDirectory(prefix="formularly-target-test-") as name:
            folder = Path(name)
            rustc = folder / "rustc"
            cargo = folder / "cargo"
            rustc.write_text("#!/bin/sh\necho /nonexistent/rustlib/x86_64-pc-windows-gnu/lib\n", encoding="utf-8")
            cargo.write_text("#!/bin/sh\necho cargo-must-not-run >&2\nexit 9\n", encoding="utf-8")
            rustc.chmod(0o755)
            cargo.chmod(0o755)
            env = os.environ.copy()
            env["RUSTC"] = str(rustc)
            env["CARGO"] = str(cargo)
            result = subprocess.run(
                [bash, str(self.SCRIPT), "x86_64-pc-windows-gnu"],
                cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("not installed", result.stderr)
            self.assertNotIn("cargo-must-not-run", result.stderr)

    def test_script_reports_a_missing_c_compiler(self):
        bash = self._bash()
        with tempfile.TemporaryDirectory(prefix="formularly-target-test-") as name:
            folder = Path(name)
            libdir = folder / "lib"
            libdir.mkdir()
            (libdir / "libstd-fake.rlib").write_bytes(b"")
            rustc = folder / "rustc"
            cargo = folder / "cargo"
            rustc.write_text(f"#!/bin/sh\necho {libdir}\n", encoding="utf-8")
            cargo.write_text("#!/bin/sh\necho cargo-must-not-run >&2\nexit 9\n", encoding="utf-8")
            rustc.chmod(0o755)
            cargo.chmod(0o755)
            env = os.environ.copy()
            env["RUSTC"] = str(rustc)
            env["CARGO"] = str(cargo)
            env["CC_x86_64_pc_windows_gnu"] = str(folder / "missing-gcc")
            result = subprocess.run(
                [bash, str(self.SCRIPT), "x86_64-pc-windows-gnu"],
                cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("MinGW-w64 C compiler", result.stderr)
            self.assertNotIn("cargo-must-not-run", result.stderr)

    def test_windows_sources_do_not_use_unstable_atomic_try_update(self):
        # Atomic integer try_update is unstable on Rust 1.93; the Windows
        # COM server must use the stable fetch_update loop instead.
        offenders = []
        for path in sorted((ROOT / "native" / "crates").rglob("*.rs")):
            text = path.read_text(encoding="utf-8")
            if ".try_update(" in text:
                for number, line in enumerate(text.splitlines(), 1):
                    if ".try_update(" in line:
                        offenders.append(f"{path.relative_to(ROOT)}:{number}")
        self.assertEqual(offenders, [])

    def _available_windows_target(self):
        rustc = os.environ.get("RUSTC") or shutil.which("rustc")
        cargo = os.environ.get("CARGO") or shutil.which("cargo")
        if not rustc or not cargo:
            return None, "Rust toolchain is not installed"
        forced = os.environ.get("FORMULARLY_WINDOWS_TARGET")
        host_windows = os.name == "nt"
        if host_windows:
            order = ["x86_64-pc-windows-msvc", "x86_64-pc-windows-gnu"]
        else:
            order = ["x86_64-pc-windows-gnu", "x86_64-pc-windows-msvc"]
        candidates = [forced] if forced else order
        for target in candidates:
            if not target:
                continue
            probe = subprocess.run(
                [rustc, "--print", "target-libdir", "--target", target],
                capture_output=True, text=True,
            )
            if probe.returncode != 0:
                continue
            libdir = Path(probe.stdout.strip())
            if not libdir.is_dir() or not list(libdir.glob("libstd-*.rlib")):
                continue
            if target.endswith("-windows-gnu"):
                cc = os.environ.get("CC_x86_64_pc_windows_gnu") or shutil.which("x86_64-w64-mingw32-gcc")
                if not cc:
                    continue
            elif not host_windows:
                cc = os.environ.get("CC_x86_64_pc_windows_msvc") or shutil.which("cl.exe")
                if not cc:
                    continue
            return target, None
        return None, "no Windows Rust target with its C compiler is installed"

    def test_workspace_compiles_for_windows_target(self):
        target, reason = self._available_windows_target()
        if target is None:
            self.skipTest(reason)
        bash = self._bash()
        env = os.environ.copy()
        env["CARGO"] = env.get("CARGO") or shutil.which("cargo")
        env["RUSTC"] = env.get("RUSTC") or shutil.which("rustc")
        result = subprocess.run(
            [bash, str(self.SCRIPT), target],
            cwd=str(ROOT), env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=1500,
        )
        self.assertEqual(result.returncode, 0, result.stdout[-4000:] + result.stderr[-4000:])
        self.assertIn(f"--target {target}", result.stdout)


if __name__ == "__main__":
    unittest.main()
