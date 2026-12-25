#!/usr/bin/env python3
"""Build a standard per-machine Windows Installer package for Formularly.

The generator runs on Linux and Windows with the Python standard library only.
It reads the same payload and registry plan as ``scripts/windows/install.ps1``
and writes a single MSI file with:

* Program Files installation (``INSTALLDIR`` under ``ProgramFiles64Folder``);
* both 64-bit and ``WOW6432Node`` COM registry views;
* Start menu and desktop shortcuts;
* an embedded cabinet with every payload file;
* Add/Remove Programs properties and an uninstaller;
* a deferred, impersonated DLL custom action (stored in the Binary table)
  that runs after RemoveFiles in the execution script, asks whether to keep
  Formularly's local data in an interactive uninstall, removes the three data
  folders silently in a silent uninstall, and logs and shows any failure;
* an optional Authenticode signing hook in ``build_installer.ps1``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import ntpath
import os
import re
import struct
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import msi_format as mf  # noqa: E402

PRODUCT_NAME = "Formularly"
PUBLISHER = "Formularly"
CLSID = "{14209B92-0A1B-571E-AF61-84383679BB38}"
PROG_ID = "Formularly.Equation"
ASSOCIATION = ".eqe"
PROTOCOL = "formularly"
DEFAULT_INSTALL_DIR = r"C:\Program Files\Formularly"
INSTALLDIR_TOKEN = "[INSTALLDIR]"
VERSION_CHECK_ACTION = "FormularlyCheckInstalledVersion"
VERSION_CHECK_SCRIPT = "FormularlyVersionCheck.js"
VERSION_CHECK_SCRIPT_TEXT = r"""// Checks installed Formularly versions before installing.
function FormularlyLog(text) {
    try {
        var record = Session.Installer.CreateRecord(0);
        record.StringData(0) = "Formularly version check: " + text;
        Session.Message(0x04000000, record);
    } catch (e) {
    }
}

function ParseVersion(text) {
    var parts = String(text || "").replace(/^\s+|\s+$/g, "").split(".");
    var values = [];
    for (var index = 0; index < 4; index++) {
        var value = index < parts.length ? parseInt(parts[index], 10) : 0;
        if (isNaN(value)) { value = 0; }
        values.push(value);
    }
    return values;
}

function CompareVersions(left, right) {
    var a = ParseVersion(left);
    var b = ParseVersion(right);
    for (var index = 0; index < 4; index++) {
        if (a[index] < b[index]) { return -1; }
        if (a[index] > b[index]) { return 1; }
    }
    return 0;
}

function CheckInstalledVersion() {
    var current = String(Session.Property("ProductVersion"));
    var upgradeCode = String(Session.Property("UpgradeCode"));
    var highest = "";
    try {
        var installer = Session.Installer;
        var related = installer.RelatedProducts(upgradeCode);
        var enumerator = new Enumerator(related);
        for (; !enumerator.atEnd(); enumerator.moveNext()) {
            var productCode = String(enumerator.item());
            var version = "";
            try {
                version = String(installer.ProductInfo(productCode, "VersionString"));
            } catch (e) {
                FormularlyLog("could not read the installed version for " + productCode + ": " + e.description);
            }
            if (version !== "") {
                FormularlyLog("related product " + productCode + " version " + version);
                if (highest === "" || CompareVersions(version, highest) > 0) {
                    highest = version;
                }
            }
        }
    } catch (e) {
        FormularlyLog("could not enumerate related products: " + e.description);
    }
    if (highest === "") {
        return 1;
    }
    Session.Property("FORMULARLY_INSTALLED_VERSION") = highest;
    var comparison = CompareVersions(highest, current);
    if (comparison > 0) {
        Session.Property("FORMULARLY_BLOCK_NEWER") = "1";
        FormularlyLog("installed version " + highest + " is newer than " + current + "; blocking");
    } else if (comparison === 0) {
        Session.Property("FORMULARLY_BLOCK_SAME") = "1";
        FormularlyLog("installed version " + highest + " is the same as " + current + "; blocking");
    } else {
        FormularlyLog("installed version " + highest + " is older than " + current + "; upgrade allowed");
    }
    return 1;
}
"""
UPGRADE_DETECT_PROPERTY = "FORMULARLY_OLDER_PRODUCTS"
BLOCK_SAME_PROPERTY = "FORMULARLY_BLOCK_SAME"
BLOCK_NEWER_PROPERTY = "FORMULARLY_BLOCK_NEWER"
INSTALLED_VERSION_PROPERTY = "FORMULARLY_INSTALLED_VERSION"
SCRIPT_FILES = (
    "common.ps1",
    "install.ps1",
    "uninstall.ps1",
    "verify.ps1",
    "check-ole.ps1",
    "check-scripts.ps1",
    "check-word.ps1",
    "install.cmd",
    "uninstall.cmd",
    "install-machine.cmd",
    "uninstall-machine.cmd",
    "README.md",
)
PAYLOAD_DIRS = ("app", "data", "office", "examples")
DOC_FILES = ("LICENSE", "README.md", "THIRD_PARTY_NOTICES.md")
PE32_MAGIC = 0x10B
PE32_PLUS_MAGIC = 0x20B
PE_MACHINE_BY_PLATFORM = {"x64": 0x8664, "arm64": 0xAA64}
PE_MACHINE_NAMES = {
    0x014C: "x86",
    0x01C0: "arm",
    0x01C4: "armv7",
    0x0200: "ia64",
    0x8664: "x64",
    0xAA64: "arm64",
}

REMOVE_DATA_DLL_NAME = "formularly_uninstall_ca.dll"


def validate_windows_executable(data: bytes, label: str, platform: str) -> Dict[str, int]:
    """Check that data is a 64-bit Windows PE executable for platform.

    The package installs Windows programs. Linux ELF executables, scripts,
    32-bit files, files without a complete PE header and programs for another
    processor architecture are refused before a package is written, so an
    unusable installer cannot be produced from non-Windows programs.
    """
    if not data:
        raise ValueError(f"{label} is empty; it must be a Windows PE executable")
    if data[:4] == b"\x7fELF":
        raise ValueError(
            f"{label} is a Linux ELF executable, not a Windows program; build the Windows executables on Windows"
        )
    if data[:2] == b"#!":
        raise ValueError(f"{label} is a script, not a Windows program; build the Windows executables on Windows")
    if len(data) < 0x40 or data[:2] != b"MZ":
        raise ValueError(f"{label} is not a Windows PE executable (missing MZ header)")
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_offset < 0x40 or pe_offset + 24 > len(data):
        raise ValueError(f"{label} is not a Windows PE executable (invalid PE header offset)")
    if data[pe_offset:pe_offset + 4] != b"PE\x00\x00":
        raise ValueError(f"{label} is not a Windows PE executable (missing PE signature)")
    machine = struct.unpack_from("<H", data, pe_offset + 4)[0]
    optional_size = struct.unpack_from("<H", data, pe_offset + 20)[0]
    optional_offset = pe_offset + 24
    if optional_size < 70 or optional_offset + optional_size > len(data):
        raise ValueError(f"{label} is not a Windows PE executable (incomplete optional header)")
    magic = struct.unpack_from("<H", data, optional_offset)[0]
    if magic == PE32_MAGIC:
        raise ValueError(f"{label} is a 32-bit Windows executable; the package needs 64-bit programs")
    if magic != PE32_PLUS_MAGIC:
        raise ValueError(f"{label} is not a Windows PE executable (unknown optional header format)")
    expected_machine = PE_MACHINE_BY_PLATFORM.get(platform)
    if expected_machine is None:
        raise ValueError(f"unsupported Windows platform: {platform}")
    if machine != expected_machine:
        actual = PE_MACHINE_NAMES.get(machine, f"0x{machine:04x}")
        raise ValueError(
            f"{label} is built for {actual}, not {platform}; build the {platform} Windows executables on Windows"
        )
    subsystem = struct.unpack_from("<H", data, optional_offset + 68)[0]
    return {"machine": machine, "subsystem": subsystem, "peOffset": pe_offset}


def _default_source_root() -> Path:
    return Path(__file__).resolve().parents[2]


def read_version(source_root: Path) -> str:
    core = source_root / "native" / "crates" / "formularly-core" / "src" / "lib.rs"
    if not core.is_file():
        raise FileNotFoundError(f"cannot find formularly-core/src/lib.rs under {source_root}")
    text = core.read_text(encoding="utf-8")
    match = re.search(r'PRODUCT_VERSION\s*:\s*&str\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+)"', text)
    if not match:
        raise ValueError("cannot read PRODUCT_VERSION from formularly-core/src/lib.rs")
    return match.group(1)


def _find_binary(source_root: Path, explicit: str, names: Sequence[str]) -> Optional[Path]:
    if explicit:
        candidate = Path(explicit)
        if not candidate.is_file():
            raise FileNotFoundError(f"executable not found: {explicit}")
        return candidate.resolve()
    for name in names:
        candidates = [
            source_root / "target" / "release" / name,
            source_root / "native" / "target" / "release" / name,
            source_root / "dist" / "windows-x64" / name,
            source_root / "dist" / name,
        ]
        if name.endswith(".exe"):
            candidates.append(source_root / "native" / "target" / "release" / name[:-4])
        for candidate in candidates:
            if candidate.is_file():
                return candidate.resolve()
    return None


def _find_remove_data_binary(source_root: Path, explicit: Optional[Path], platform: str) -> Path:
    if explicit is not None:
        candidate = Path(explicit)
        if not candidate.is_file():
            raise FileNotFoundError(f"uninstall helper DLL not found: {explicit}")
        return candidate.resolve()
    triples = {
        "x64": ["x86_64-pc-windows-msvc", "x86_64-pc-windows-gnu"],
        "arm64": ["aarch64-pc-windows-msvc"],
    }[platform]
    candidates = [source_root / "target" / triple / "release" / REMOVE_DATA_DLL_NAME for triple in triples]
    candidates += [
        source_root / "target" / "release" / REMOVE_DATA_DLL_NAME,
        source_root / "native" / "target" / "release" / REMOVE_DATA_DLL_NAME,
        source_root / "dist" / "windows-x64" / REMOVE_DATA_DLL_NAME,
        source_root / "dist" / REMOVE_DATA_DLL_NAME,
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise FileNotFoundError(
        REMOVE_DATA_DLL_NAME
        + " was not found; build it with cargo build --release -p formularly-uninstall-ca or pass --remove-data-binary"
    )


def _safe_identifier(prefix: str, text: str, limit: int = 60) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.]", "_", text)
    value = prefix + cleaned
    if len(value) > limit:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
        value = value[: limit - 9] + "_" + digest
    return value


def collect_payload(
    source_root: Path,
    binary: Optional[Path],
    desktop_binary: Optional[Path],
    version: str,
    console_binary: Optional[Path] = None,
    window_binary: Optional[Path] = None,
    platform: str = "x64",
) -> List[Tuple[str, bytes]]:
    items: Dict[str, bytes] = {}
    if binary is None or not binary.is_file():
        raise FileNotFoundError("formularly.exe was not found; build it with cargo build --release -p formularly-cli or pass --binary")
    binary_data = binary.read_bytes()
    validate_windows_executable(binary_data, f"formularly.exe ({binary})", platform)
    items["formularly.exe"] = binary_data
    if desktop_binary is not None and desktop_binary.is_file():
        desktop_data = desktop_binary.read_bytes()
        validate_windows_executable(desktop_data, f"formularly-desktop.exe ({desktop_binary})", platform)
        items["formularly-desktop.exe"] = desktop_data
    if window_binary is not None and window_binary.is_file():
        window_data = window_binary.read_bytes()
        validate_windows_executable(window_data, f"formularly-window.exe ({window_binary})", platform)
        items["formularly-window.exe"] = window_data
    if console_binary is not None and console_binary.is_file():
        # The console-subsystem launcher is installed as formularly.com so
        # cmd.exe and PowerShell resolve it before the windowed formularly.exe
        # when the user types "formularly".
        console_data = console_binary.read_bytes()
        validate_windows_executable(console_data, f"the console launcher ({console_binary})", platform)
        items["formularly.com"] = console_data
    for directory in PAYLOAD_DIRS:
        source_dir = source_root / directory
        if not source_dir.is_dir():
            raise FileNotFoundError(f"missing source folder: {source_dir}")
        for path in sorted(source_dir.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            relative = path.relative_to(source_root).as_posix()
            items[relative] = path.read_bytes()
    for script_name in SCRIPT_FILES:
        path = source_root / "scripts" / "windows" / script_name
        if path.is_file():
            items[f"scripts/windows/{script_name}"] = path.read_bytes()
    for doc_name in DOC_FILES:
        path = source_root / doc_name
        if path.is_file():
            items[doc_name] = path.read_bytes()
    icon = source_root / "scripts" / "windows" / "payload" / "formularly.ico"
    if icon.is_file():
        items["formularly.ico"] = icon.read_bytes()
    items["VERSION"] = (version + "\r\n").encode("utf-8")
    return [(name, items[name]) for name in sorted(items)]


def _quoted(value: str) -> str:
    return '"' + value + '"'


def _class_entries(classes_root: str, exe: str) -> List[Dict[str, str]]:
    entries: List[Dict[str, str]] = []
    quoted_exe = _quoted(exe)

    def add(key: str, name: str = "", value: str = "") -> None:
        entries.append({"Key": key, "Name": name, "Value": value})

    prog = classes_root + "\\" + PROG_ID
    clsid = classes_root + "\\CLSID\\" + CLSID
    formats = [
        "Formularly Equation Data",
        "Formularly Equation",
        "CF_METAFILEPICT",
        "CF_ENHMETAFILE",
        "CF_UNICODETEXT",
        "LaTeX",
    ]
    add(prog, "", "Formularly Equation")
    add(prog + "\\CLSID", "", CLSID)
    add(prog + "\\Insertable")
    add(prog + "\\DefaultIcon", "", quoted_exe + ",0")
    add(prog + "\\shell\\open\\command", "", quoted_exe + ' --open-object "%1"')
    add(prog + "\\Protocol\\StdFileEditing\\Server", "", quoted_exe)
    add(prog + "\\Protocol\\StdFileEditing\\Verb\\0", "", "&Open")
    add(
        prog + "\\Protocol\\StdFileEditing\\RequestDataFormats",
        "",
        "Formularly Equation Data,Formularly Equation,CF_METAFILEPICT,CF_ENHMETAFILE,CF_UNICODETEXT",
    )
    add(
        prog + "\\Protocol\\StdFileEditing\\SetDataFormats",
        "",
        "Formularly Equation Data,Formularly Equation,CF_METAFILEPICT,CF_ENHMETAFILE,CF_UNICODETEXT",
    )
    add(clsid, "", "Formularly Equation")
    add(clsid + "\\DefaultIcon", "", quoted_exe + ",0")
    add(clsid + "\\ProgID", "", PROG_ID)
    add(clsid + "\\VersionIndependentProgID", "", PROG_ID)
    add(clsid + "\\LocalServer32", "", quoted_exe)
    add(clsid + "\\InProcHandler32", "", "ole32.dll")
    add(clsid + "\\Verb\\0", "", "&Open,0,2")
    add(clsid + "\\Verb\\1", "", "&Edit,0,2")
    add(clsid + "\\AuxUserType\\2", "", "Equation")
    add(clsid + "\\AuxUserType\\3", "", "Formularly Equation")
    add(clsid + "\\MiscStatus", "", "0")
    for index, value in enumerate(formats):
        add(clsid + "\\DataFormats\\GetSet\\" + str(index), "", value)
    return entries


def _normalise_install_dir(install_dir: str) -> str:
    value = (install_dir or DEFAULT_INSTALL_DIR).strip().rstrip("\\/")
    return value or DEFAULT_INSTALL_DIR


def format_install_dir_value(value: str, install_dir: str) -> str:
    """Replace a literal install folder in a registry value with [INSTALLDIR].

    Registry.Value is a formatted string in Windows Installer, so
    [INSTALLDIR] resolves to the folder the package is actually installed
    into (including an INSTALLDIR override on the msiexec command line).
    """
    install = _normalise_install_dir(install_dir)
    if not value or not install:
        return value
    # Windows Installer resolves a folder property with its trailing backslash
    # ("C:\Program Files\Formularly\"), so a path inside it is written
    # "[INSTALLDIR]formularly.exe": the separator after the folder belongs to
    # the token. Keeping it gave "...\Formularly\\formularly.exe" in the registry.
    inside = re.compile(re.escape(install) + r"[\\/]", re.IGNORECASE)
    value = inside.sub(lambda _match: INSTALLDIR_TOKEN, value)
    pattern = re.compile(re.escape(install) + r"(?=[\"']|$)", re.IGNORECASE)
    return pattern.sub(lambda _match: INSTALLDIR_TOKEN, value)


def registry_entries_for(install_dir: str = DEFAULT_INSTALL_DIR, *, formatted: bool = True) -> List[Dict[str, str]]:
    """Registry entries for the MSI package.

    With ``formatted=True`` (the package default) values use the Windows
    Installer format token ``[INSTALLDIR]`` so they follow the real install
    folder. ``formatted=False`` gives the literal values used by the script
    installation plan.
    """
    install_dir = _normalise_install_dir(install_dir)
    # [INSTALLDIR] already ends with a backslash when Windows Installer resolves it.
    exe = INSTALLDIR_TOKEN + "formularly.exe" if formatted else install_dir + "\\formularly.exe"
    classes = "HKLM:\\Software\\Classes"
    entries: List[Dict[str, str]] = []
    entries += _class_entries(classes, exe)
    entries += _class_entries(classes + "\\WOW6432Node", exe)
    quoted_exe = _quoted(exe)
    entries.append({"Key": classes + "\\" + ASSOCIATION, "Name": "", "Value": PROG_ID})
    entries.append({"Key": classes + "\\" + PROTOCOL, "Name": "", "Value": "URL:Formularly Protocol"})
    entries.append({"Key": classes + "\\" + PROTOCOL, "Name": "URL Protocol", "Value": ""})
    entries.append({"Key": classes + "\\" + PROTOCOL + "\\shell\\open\\command", "Name": "", "Value": quoted_exe + ' "%1"'})
    return entries


def registry_entries_with_install_token(entries: Sequence[Dict[str, str]], install_dir: str) -> List[Dict[str, str]]:
    converted: List[Dict[str, str]] = []
    for entry in entries:
        item = {str(key): str(value) if value is not None else "" for key, value in entry.items()}
        item["Value"] = format_install_dir_value(str(item.get("Value", "")), install_dir)
        converted.append(item)
    return converted


def msi_version(version: str) -> str:
    """The three-field version Windows Installer compares in the Upgrade table."""
    parts = [part for part in version.strip().split(".") if part != ""]
    return ".".join(parts[:3]) if parts else version


def load_plan_registry(plan_path: Path) -> Tuple[List[Dict[str, str]], Optional[str], Optional[str]]:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if plan.get("scope") not in (None, "machine"):
        raise ValueError("the installer plan must be machine-wide (-MachineWide)")
    entries = []
    for entry in plan.get("registry", []):
        key = str(entry.get("Key", ""))
        if not key.upper().startswith("HKLM:\\"):
            raise ValueError(f"machine-wide plan contains a non-HKLM key: {key}")
        entries.append({"Key": key, "Name": str(entry.get("Name", "")), "Value": str(entry.get("Value", ""))})
    return entries, plan.get("version"), plan.get("installDir")


def _add_directory_tree(
    directories: Dict[str, Dict[str, object]],
    used_names: Dict[str, set],
    rel_dir: str,
) -> str:
    if rel_dir in ("", "."):
        return "INSTALLDIR"
    parts = [part for part in rel_dir.split("/") if part]
    parent_id = "INSTALLDIR"
    accumulated = ""
    for part in parts:
        accumulated = part if not accumulated else accumulated + "/" + part
        identifier = _safe_identifier("D_", accumulated.replace("/", "_"))
        if identifier not in directories:
            used = used_names.setdefault(parent_id, set())
            default_dir = mf.directory_default_dir(part, used)
            directories[identifier] = {
                "Directory": identifier,
                "Directory_Parent": parent_id,
                "DefaultDir": default_dir,
            }
        parent_id = identifier
    return parent_id


def build_package(
    source_root: Path,
    binary: Path,
    desktop_binary: Optional[Path] = None,
    install_dir: str = DEFAULT_INSTALL_DIR,
    platform: str = "x64",
    version: Optional[str] = None,
    plan_registry: Optional[List[Dict[str, str]]] = None,
    compress: bool = True,
    console_binary: Optional[Path] = None,
    remove_data_binary: Optional[Path] = None,
    window_binary: Optional[Path] = None,
) -> Tuple[bytes, Dict[str, object], Dict[str, bytes]]:
    source_root = source_root.resolve()
    version = version or read_version(source_root)
    if platform not in ("x64", "arm64"):
        raise ValueError("platform must be x64 or arm64")
    install_dir = install_dir.rstrip("\\/")
    payload = collect_payload(source_root, binary, desktop_binary, version, console_binary, window_binary, platform)
    payload_map = {name: data for name, data in payload}
    remove_data_dll = _find_remove_data_binary(source_root, remove_data_binary, platform)
    remove_data_bytes = remove_data_dll.read_bytes()
    if not remove_data_bytes:
        raise ValueError(f"uninstall helper DLL is empty: {remove_data_dll}")
    digest = hashlib.sha256()
    for name, data in payload:
        digest.update(name.encode("utf-8") + b"\x00" + hashlib.sha256(data).digest())
    digest.update(b"remove-data-dll\x00" + hashlib.sha256(remove_data_bytes).digest())
    payload_digest = digest.hexdigest()
    upgrade_code = mf.deterministic_guid("formularly/upgrade-code")
    product_code = mf.deterministic_guid(f"formularly/product/{platform}/{version}")
    package_code = mf.deterministic_guid(f"formularly/package/{platform}/{version}/{payload_digest}")

    directories: Dict[str, Dict[str, object]] = {
        "TARGETDIR": {"Directory": "TARGETDIR", "Directory_Parent": None, "DefaultDir": "SourceDir"},
        "ProgramFiles64Folder": {"Directory": "ProgramFiles64Folder", "Directory_Parent": "TARGETDIR", "DefaultDir": "."},
        "ProgramMenuFolder": {"Directory": "ProgramMenuFolder", "Directory_Parent": "TARGETDIR", "DefaultDir": "."},
        "DesktopFolder": {"Directory": "DesktopFolder", "Directory_Parent": "TARGETDIR", "DefaultDir": "."},
        "INSTALLDIR": {
            "Directory": "INSTALLDIR",
            "Directory_Parent": "ProgramFiles64Folder",
            "DefaultDir": mf.directory_default_dir("Formularly", set()),
        },
    }
    used_names: Dict[str, set] = {}

    file_rows: List[Dict[str, object]] = []
    component_rows: List[Dict[str, object]] = []
    cab_entries: List[Tuple[str, bytes]] = []
    file_key_by_path: Dict[str, str] = {}
    component_by_path: Dict[str, str] = {}
    used_files: Dict[str, set] = {}
    width = max(5, len(str(len(payload))))
    for index, (relative, data) in enumerate(payload, start=1):
        directory_rel = relative.rsplit("/", 1)[0] if "/" in relative else ""
        directory_id = _add_directory_tree(directories, used_names, directory_rel)
        file_key = f"File{index:0{width}d}"
        component_key = f"Cmp{index:0{width}d}"
        filename = relative.rsplit("/", 1)[-1]
        used = used_files.setdefault(directory_id, set())
        file_name = mf.file_name_column(filename, used)
        file_rows.append(
            {
                "File": file_key,
                "Component_": component_key,
                "FileName": file_name,
                "FileSize": len(data),
                "Version": None,
                "Language": None,
                "Attributes": 16384,
                "Sequence": index,
            }
        )
        component_rows.append(
            {
                "Component": component_key,
                "ComponentId": mf.deterministic_guid("formularly/component/" + relative),
                "Directory_": directory_id,
                "Attributes": 256,
                "Condition": None,
                "KeyPath": file_key,
            }
        )
        cab_entries.append((file_key, data))
        file_key_by_path[relative] = file_key
        component_by_path[relative] = component_key

    if "formularly.exe" not in file_key_by_path:
        raise ValueError("payload does not contain formularly.exe")
    exe_file_key = file_key_by_path["formularly.exe"]

    source_registry = plan_registry if plan_registry is not None else registry_entries_for(install_dir, formatted=False)
    registry_entries = registry_entries_with_install_token(source_registry, install_dir)
    registry_rows: List[Dict[str, object]] = []
    reg64_ids: List[str] = []
    reg32_ids: List[str] = []
    for index, entry in enumerate(registry_entries, start=1):
        key = str(entry["Key"])
        relative_key = key[len("HKLM:\\"):] if key.upper().startswith("HKLM:\\") else key
        registry_id = f"Reg{index:05d}"
        is_32 = "\\WOW6432Node\\" in "\\" + relative_key + "\\" or "\\WOW6432Node\\" in relative_key
        if is_32:
            reg32_ids.append(registry_id)
        else:
            reg64_ids.append(registry_id)
        name = entry.get("Name", "")
        value = entry.get("Value", "")
        registry_rows.append(
            {
                "Registry": registry_id,
                "Root": 2,
                "Key": relative_key,
                "Name": name if name else None,
                "Value": value if value != "" else "",
                "Component_": "CmpRegistry32" if is_32 else "CmpRegistry64",
            }
        )
    for component_name, ids, suffix in (
        ("CmpRegistry64", reg64_ids, "64"),
        ("CmpRegistry32", reg32_ids, "32"),
    ):
        if not ids:
            continue
        component_rows.append(
            {
                "Component": component_name,
                "ComponentId": mf.deterministic_guid("formularly/component/registry/" + suffix),
                "Directory_": "INSTALLDIR",
                "Attributes": 260,
                "Condition": None,
                "KeyPath": ids[0],
            }
        )

    icon_path = source_root / "scripts" / "windows" / "payload" / "formularly.ico"
    has_icon = icon_path.is_file()
    shortcut_rows: List[Dict[str, object]] = []
    shortcut_name = mf.short_name("Formularly.lnk", set())
    for shortcut_id, directory_id in (("StartMenuShortcut", "ProgramMenuFolder"), ("DesktopShortcut", "DesktopFolder")):
        shortcut_rows.append(
            {
                "Shortcut": shortcut_id,
                "Directory_": directory_id,
                "Name": shortcut_name,
                "Component_": component_by_path["formularly.exe"],
                "Target": f"[#{exe_file_key}]",
                "Arguments": None,
                "Description": "Formularly equation editor",
                "Hotkey": None,
                "Icon_": "Formularly.ico" if has_icon else None,
                "IconIndex": 0 if has_icon else None,
                "ShowCmd": 1,
                "WkDir": "INSTALLDIR",
            }
        )

    properties = {
        "ProductCode": product_code,
        "ProductVersion": version,
        "ProductName": PRODUCT_NAME,
        "Manufacturer": PUBLISHER,
        "ProductLanguage": "1033",
        "UpgradeCode": upgrade_code,
        "ALLUSERS": "1",
        "ARPNOMODIFY": "1",
        "ARPNOREPAIR": "1",
        "ARPCONTACT": PUBLISHER,
        "ARPCOMMENTS": "Formularly equation editor",
        BLOCK_SAME_PROPERTY: "0",
        BLOCK_NEWER_PROPERTY: "0",
        INSTALLED_VERSION_PROPERTY: "none",
        "SecureCustomProperties": ";".join(
            (
                BLOCK_SAME_PROPERTY,
                BLOCK_NEWER_PROPERTY,
                INSTALLED_VERSION_PROPERTY,
                UPGRADE_DETECT_PROPERTY,
            )
        ),
    }
    if _normalise_install_dir(install_dir).lower() != _normalise_install_dir(DEFAULT_INSTALL_DIR).lower():
        # A non-default default folder is selected by defining INSTALLDIR
        # before CostFinalize; a command-line INSTALLDIR=... still overrides it.
        properties["INSTALLDIR"] = _normalise_install_dir(install_dir)
    if has_icon:
        properties["ARPPRODUCTICON"] = "Formularly.ico"
    property_rows = [{"Property": name, "Value": value} for name, value in sorted(properties.items())]

    feature_rows = [
        {
            "Feature": "Formularly",
            "Feature_Parent": None,
            "Title": PRODUCT_NAME,
            "Description": "Formularly equation editor",
            "Display": 1,
            "Level": 1,
            "Directory_": "INSTALLDIR",
            "Attributes": 0,
        }
    ]
    feature_component_rows = [
        {"Feature_": "Formularly", "Component_": component["Component"]}
        for component in sorted(component_rows, key=lambda row: str(row["Component"]))
    ]

    execute_sequence = [
        # Detect the exact installed version before LaunchConditions, because
        # Windows Installer version ranges only compare three version fields.
        (VERSION_CHECK_ACTION, 40),
        ("LaunchConditions", 100),
        ("FindRelatedProducts", 150),
        ("CostInitialize", 800),
        ("FileCost", 900),
        ("CostFinalize", 1000),
        # The Installed apps entry shows the real folder only when the property
        # holds the resolved path, which exists once costing has finished.
        ("FormularlySetInstallLocation", 1001),
        # Close a running Formularly (from this folder and from the folder of
        # an older version being removed) before Windows Installer checks for
        # files in use. Formularly's programs do not answer the Restart
        # Manager, so otherwise their open files are renamed and the old
        # programs keep running until the next restart.
        (mf.CLOSE_RUNNING_ACTION, 1390),
        ("InstallValidate", 1400),
        # Early major-upgrade removal, between InstallValidate and
        # InstallInitialize as Windows Installer requires.
        ("RemoveExistingProducts", 1450),
        ("InstallInitialize", 1500),
        ("ProcessComponents", 1600),
        ("UnpublishFeatures", 1800),
        ("RemoveRegistryValues", 2600),
        ("RemoveShortcuts", 3200),
        ("RemoveFiles", 3500),
        ("RemoveFolders", 3600),
        ("InstallFiles", 4000),
        ("CreateShortcuts", 4500),
        ("WriteRegistryValues", 5000),
        ("RegisterUser", 6000),
        ("RegisterProduct", 6100),
        ("PublishFeatures", 6300),
        ("PublishProduct", 6400),
        # Store the resolved data folder and UI level into the deferred
        # action's CustomActionData property while the execution script is
        # generated, then queue the DLL action itself for the script. A
        # deferred action runs at its sequence position in the script, after
        # RemoveFiles; an immediate action would run now, before RemoveFiles.
        (mf.REMOVE_DATA_SET_DATA_ACTION, 6480),
        (mf.REMOVE_DATA_ACTION, 6500),
        ("InstallFinalize", 6600),
    ]
    execute_rows = []
    for action, sequence in execute_sequence:
        condition = None
        if action in (mf.REMOVE_DATA_ACTION, mf.REMOVE_DATA_SET_DATA_ACTION):
            condition = mf.REMOVE_DATA_CONDITION
        elif action == VERSION_CHECK_ACTION:
            # Never block an uninstall, and do not run again while an older
            # package is being removed during an upgrade.
            condition = 'NOT REMOVE AND NOT UPGRADINGPRODUCTCODE'
        execute_rows.append({"Action": action, "Condition": condition, "Sequence": sequence})
    ui_rows = [
        {"Action": VERSION_CHECK_ACTION, "Condition": 'NOT REMOVE AND NOT UPGRADINGPRODUCTCODE', "Sequence": 40},
        {"Action": "LaunchConditions", "Condition": None, "Sequence": 100},
        # Needed here as well: with the full user interface the server skips
        # FindRelatedProducts as "already done on client side" even when the
        # interface sequence does not have it, so an older version would never
        # be found and never removed (two entries in Installed apps).
        {"Action": "FindRelatedProducts", "Condition": None, "Sequence": 150},
        {"Action": "CostInitialize", "Condition": None, "Sequence": 800},
        {"Action": "FileCost", "Condition": None, "Sequence": 900},
        {"Action": "CostFinalize", "Condition": None, "Sequence": 1000},
        {"Action": "ExecuteAction", "Condition": None, "Sequence": 1300},
    ]

    upgrade_rows = [
        {
            "UpgradeCode": upgrade_code,
            "VersionMin": None,
            # Windows Installer compares only the first three version fields.
            # VersionMax is inclusive because two releases can differ only in
            # the fourth field; VERSION_CHECK_ACTION blocks the same or a newer
            # exact version before RemoveExistingProducts can run.
            "VersionMax": msi_version(version),
            "Language": None,
            "Attributes": 512,  # msidbUpgradeAttributesVersionMaxInclusive
            "Remove": None,  # empty means REMOVE=ALL
            "ActionProperty": UPGRADE_DETECT_PROPERTY,
        }
    ]

    database = mf.MsiDatabase()
    database.add_table("Property", property_rows)
    database.add_table("Directory", list(directories.values()))
    database.add_table("Component", component_rows)
    database.add_table("File", file_rows)
    database.add_table("Feature", feature_rows)
    database.add_table("FeatureComponents", feature_component_rows)
    database.add_table(
        "Media",
        [
            {
                "DiskId": 1,
                "LastSequence": len(file_rows),
                "DiskPrompt": None,
                "Cabinet": "#Formularly.cab",
                "VolumeLabel": None,
                "Source": None,
            }
        ],
    )
    database.add_table("Registry", registry_rows)
    database.add_table("Shortcut", shortcut_rows)
    database.add_table(
        "CustomAction",
        [
            {
                # Immediate type 51 sets the property named after the deferred
                # action; Windows Installer copies its value into the script
                # as the deferred action's CustomActionData property.
                "Action": mf.REMOVE_DATA_SET_DATA_ACTION,
                "Type": mf.CUSTOM_ACTION_TYPE_PROPERTY,
                "Source": mf.REMOVE_DATA_ACTION,
                "Target": mf.REMOVE_DATA_CUSTOM_ACTION_DATA,
            },
            {
                # Deferred (msidbCustomActionTypeInScript) DLL from the Binary
                # table; impersonated because msidbCustomActionTypeNoImpersonate
                # is not set, so it runs as the installing user.
                "Action": mf.REMOVE_DATA_ACTION,
                "Type": mf.CUSTOM_ACTION_TYPE_DLL | mf.CUSTOM_ACTION_IN_SCRIPT,
                "Source": mf.REMOVE_DATA_BINARY,
                "Target": mf.REMOVE_DATA_ENTRY_POINT,
            },
            {
                # Immediate DLL action from the same Binary row; the Continue
                # flag means a program it cannot close never stops the
                # installation (Windows Installer then handles the file).
                "Action": mf.CLOSE_RUNNING_ACTION,
                "Type": mf.CLOSE_RUNNING_TYPE,
                "Source": mf.REMOVE_DATA_BINARY,
                "Target": mf.CLOSE_RUNNING_ENTRY_POINT,
            },
            {
                # Type 51 sets a property from a formatted value.
                "Action": "FormularlySetInstallLocation",
                "Type": 51,
                "Source": "ARPINSTALLLOCATION",
                "Target": "[INSTALLDIR]",
            },
            {
                "Action": VERSION_CHECK_ACTION,
                "Type": 5,
                "Source": VERSION_CHECK_SCRIPT,
                "Target": "CheckInstalledVersion",
            },
        ],
    )
    database.add_table("InstallExecuteSequence", execute_rows)
    database.add_table("InstallUISequence", ui_rows)
    database.add_table("Upgrade", upgrade_rows)
    # A stream column holds 1 when the row has its stream ("Table.Key").
    database.add_table(
        "Binary",
        [
            {"Name": mf.REMOVE_DATA_BINARY, "Data": 1},
            {"Name": VERSION_CHECK_SCRIPT, "Data": 1},
        ],
    )
    if has_icon:
        database.add_table("Icon", [{"Name": "Formularly.ico", "Data": 1}])
    database.add_table(
        "LaunchCondition",
        [
            {
                # Windows Installer reports VersionNT 603 on Windows 8.1, 10 and 11
                # alike, so a test for 1000 or higher refuses every system.
                "Condition": "VersionNT64 >= 603",
                "Description": "Formularly requires 64-bit Windows 10 or newer.",
            },
            {
                "Condition": BLOCK_SAME_PROPERTY + " <> 1",
                "Description": "This version of Formularly is already installed. Use Settings > Apps > Installed apps to repair or uninstall it.",
            },
            {
                "Condition": BLOCK_NEWER_PROPERTY + " <> 1",
                "Description": "A newer version of Formularly is already installed. Uninstall it before installing this version.",
            },
        ],
    )
    database.add_stream("Formularly.cab", mf.build_cab(cab_entries, compress=compress))
    database.add_stream("Binary." + mf.REMOVE_DATA_BINARY, remove_data_bytes)
    database.add_stream("Binary." + VERSION_CHECK_SCRIPT, VERSION_CHECK_SCRIPT_TEXT.encode("ascii"))
    if has_icon:
        database.add_stream("Icon.Formularly.ico", icon_path.read_bytes())

    summary = mf.build_summary_info(version, package_code, platform=platform, language=1033)
    msi_bytes = database.build(summary)

    expected_files = {key: data for key, data in cab_entries}
    report = mf.validate_msi(msi_bytes, expected_files=expected_files)
    if not report["ok"]:
        raise ValueError("generated MSI failed validation: " + "; ".join(report["problems"]))
    metadata = {
        "ok": True,
        "version": version,
        "platform": platform,
        "installDir": install_dir,
        "productCode": product_code,
        "upgradeCode": upgrade_code,
        "packageCode": package_code,
        "payloadDigest": payload_digest,
        "removeDataBinary": remove_data_dll.name,
        "removeDataBinarySize": len(remove_data_bytes),
        "removeDataBinarySha256": hashlib.sha256(remove_data_bytes).hexdigest(),
        "fileCount": len(file_rows),
        "registryValues": len(registry_rows),
        "shortcutCount": len(shortcut_rows),
        "compressed": compress,
    }
    return msi_bytes, metadata, expected_files


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build the Formularly Windows Installer package (.msi).")
    parser.add_argument("--source-dir", default=str(_default_source_root()), help="project checkout")
    parser.add_argument("--binary", default="", help="formularly.exe to install")
    parser.add_argument("--desktop-binary", default="", help="optional formularly-desktop.exe to install")
    parser.add_argument("--console-binary", default="", help="optional console launcher installed as formularly.com")
    parser.add_argument("--remove-data-binary", default="", help="DLL custom action that removes local data on uninstall")
    parser.add_argument("--window-binary", default="", help="optional formularly-window.exe native window host")
    parser.add_argument("--install-dir", default=DEFAULT_INSTALL_DIR, help="default installation folder in the package")
    parser.add_argument("--platform", default="x64", choices=("x64", "arm64"), help="target Windows architecture")
    parser.add_argument("--version", default="", help="product version override")
    parser.add_argument("--plan", default="", help="machine-wide installation plan JSON from install.ps1 -DryRun")
    parser.add_argument("--output", default="", help="output .msi file")
    parser.add_argument("--json", default="", help="write a summary JSON file")
    parser.add_argument("--dry-run", action="store_true", help="validate and print the plan without writing the MSI")
    parser.add_argument("--no-compress", action="store_true", help="store cabinet files without compression")
    parser.add_argument("--quiet", action="store_true", help="print only the summary JSON")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    source_root = Path(args.source_dir).resolve()
    try:
        plan_registry = None
        version = args.version or ""
        install_dir = args.install_dir
        if args.plan:
            plan_registry, plan_version, plan_install = load_plan_registry(Path(args.plan))
            version = version or (plan_version or "")
            if plan_install and args.install_dir == DEFAULT_INSTALL_DIR:
                install_dir = plan_install
        version = version or read_version(source_root)
        if args.binary:
            binary = Path(args.binary)
            if not binary.is_file():
                raise FileNotFoundError(f"executable not found: {binary}")
            binary = binary.resolve()
        else:
            binary = _find_binary(source_root, "", ["formularly.exe"])
            if binary is None:
                raise FileNotFoundError("formularly.exe was not found; build it or pass --binary")
        desktop_binary = _find_binary(source_root, args.desktop_binary, ["formularly-desktop.exe"])
        if args.console_binary:
            console_binary = Path(args.console_binary)
            if not console_binary.is_file():
                raise FileNotFoundError(f"console launcher not found: {console_binary}")
            console_binary = console_binary.resolve()
        else:
            console_binary = _find_binary(source_root, "", ["formularly-console.exe", "formularly.com"])
        remove_data_binary = None
        if args.remove_data_binary:
            candidate = Path(args.remove_data_binary)
            if not candidate.is_file():
                raise FileNotFoundError(f"uninstall helper DLL not found: {args.remove_data_binary}")
            remove_data_binary = candidate.resolve()
        window_binary = _find_binary(source_root, args.window_binary, ["formularly-window.exe"])
        msi_bytes, metadata, _ = build_package(
            source_root=source_root,
            binary=binary,
            desktop_binary=desktop_binary,
            install_dir=install_dir,
            platform=args.platform,
            version=version,
            plan_registry=plan_registry,
            compress=not args.no_compress,
            console_binary=console_binary,
            remove_data_binary=remove_data_binary,
            window_binary=window_binary,
        )
        output = Path(args.output) if args.output else source_root / "build" / "windows" / f"Formularly-{version}-win-{args.platform}.msi"
        output = output.resolve()
        metadata["output"] = str(output)
        metadata["size"] = len(msi_bytes)
        metadata["sha256"] = hashlib.sha256(msi_bytes).hexdigest()
        metadata["dryRun"] = bool(args.dry_run)
        if not args.dry_run:
            output.parent.mkdir(parents=True, exist_ok=True)
            temporary = output.with_name(output.name + f".tmp-{os.getpid()}")
            temporary.write_bytes(msi_bytes)
            os.replace(temporary, output)
        if args.json:
            json_path = Path(args.json)
            json_path.parent.mkdir(parents=True, exist_ok=True)
            json_path.write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if not args.quiet:
            print(json.dumps(metadata, indent=2, sort_keys=True))
        return 0
    except Exception as exc:  # noqa: BLE001 - command line boundary
        sys.stderr.write(f"error: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
