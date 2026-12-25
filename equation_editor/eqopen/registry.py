"""Windows registration artifacts for Formularly-owned equations.

Writes per-user registry files (``HKEY_CURRENT_USER\\Software\\Classes``), so
no administrator rights are needed and uninstalling leaves the machine clean.
The entries follow the standard OLE embedding registration that makes Word and
PowerPoint show Formularly's equation class as an insertable object and route
its double-click verb to Formularly, plus a ``formularly://`` URL protocol
handler and an ``.eqe`` file association.

The generated ``.reg`` files are UTF-16LE with a byte-order mark and CRLF
line endings, which is what ``reg.exe`` expects on every Windows version.
"""
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .settings import atomic_write_bytes, atomic_write_text

PROG_ID = "Formularly.Equation"
VERSIONED_PROG_ID = "Formularly.Equation.1"
FILE_PROG_ID = "Formularly.EquationFile"
FILE_EXTENSION = ".eqe"
URL_SCHEME = "formularly"
CLSID = "{" + str(uuid.uuid5(uuid.NAMESPACE_URL, "https://formularly.app/clsid/Formularly.Equation")).upper() + "}"
APP_NAME = "Formularly"
APP_VERSION = "0.4.1.0"
REG_HEADER = "Windows Registry Editor Version 5.00"
CLASSES_ROOT = r"HKEY_CURRENT_USER\Software\Classes"
CAPABILITIES_KEY = r"HKEY_CURRENT_USER\Software\Formularly\Capabilities"
REGISTERED_APPS_KEY = r"HKEY_CURRENT_USER\Software\RegisteredApplications"

DEFAULT_EXE = r"C:\Program Files\Formularly\Formularly.exe"


class RegistryError(ValueError):
    """A registry value cannot be represented in a ``.reg`` file."""


@dataclass
class RegEntry:
    """One registry key: ``values`` maps value name ("" for default) to data.

    A value of ``None`` deletes that value; ``delete_key=True`` removes the
    whole key and is only emitted in uninstall files.
    """

    key: str
    values: Dict[str, Optional[str]] = field(default_factory=dict)
    delete_key: bool = False

    def set(self, name: str, value: Optional[str]) -> "RegEntry":
        self.values[name] = value
        return self


def _escape_reg_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _quote_name(name: str) -> str:
    if name == "":
        return "@"
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _render_value(name: str, value: Optional[str]) -> str:
    if value is None:
        return f"{_quote_name(name)}=-"
    if not isinstance(value, str):
        raise RegistryError("Registry values must be strings")
    if any(ch in value for ch in ("\r", "\n", "\x00")):
        raise RegistryError("Registry values must not contain line breaks or NUL")
    return f'{_quote_name(name)}="{_escape_reg_string(value)}"'


def render_reg(entries: Sequence[RegEntry], *, header: str = REG_HEADER) -> str:
    """Render entries as ``.reg`` text with CRLF line endings."""
    lines: List[str] = [header, ""]
    for entry in entries:
        key = entry.key.replace("/", "\\")
        if entry.delete_key:
            lines.append(f"[-{key}]")
            lines.append("")
            continue
        lines.append(f"[{key}]")
        for name, value in entry.values.items():
            lines.append(_render_value(name, value))
        lines.append("")
    return "\r\n".join(lines)


def write_reg_file(path: "str | Path", text: str) -> Path:
    """Write ``text`` as UTF-16LE with BOM and CRLF, the format ``reg.exe`` reads."""
    target = Path(path)
    data = b"\xff\xfe" + text.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le")
    atomic_write_bytes(target, data, mode=0o644)
    return target


def _exe_value(exe_path: str) -> str:
    if not isinstance(exe_path, str) or not exe_path.strip():
        raise RegistryError("An executable path is required")
    if any(ch in exe_path for ch in ('\r', '\n', '\x00')):
        raise RegistryError("Executable path contains control characters")
    if '"' in exe_path:
        raise RegistryError("Executable path must not contain a double quote")
    return exe_path


def install_entries(exe_path: str = DEFAULT_EXE, *, app_version: str = APP_VERSION) -> List[RegEntry]:
    """Registry keys that register the Formularly equation class for one user.

    Windows COM, OLE and Explorer read class data from the *default value* of
    a named subkey: ``ProgID\\CLSID``, ``CLSID\\{...}\\LocalServer32``,
    ``ProgID\\Protocol\\StdFileEditing\\Server``, ``ProgID\\shell\\open\\command``
    and so on. Each of those is therefore emitted as its own key with a single
    empty-name value; only free-form lists such as ``Capabilities`` and the
    ``OpenWithProgids`` marker keep named values.
    """
    exe = _exe_value(exe_path)
    quoted_exe = f'"{exe}"'
    icon = f'"{exe}",0'
    classes = CLASSES_ROOT
    entries: List[RegEntry] = []

    progid = f"{classes}\\{PROG_ID}"
    entries.append(RegEntry(progid, {"": "Formularly Equation"}))
    entries.append(RegEntry(f"{progid}\\CLSID", {"": CLSID}))
    entries.append(RegEntry(f"{progid}\\Insertable", {"": ""}))
    entries.append(RegEntry(f"{progid}\\DefaultIcon", {"": icon}))
    entries.append(RegEntry(f"{progid}\\Protocol\\StdFileEditing\\Server", {"": quoted_exe}))
    entries.append(RegEntry(f"{progid}\\Protocol\\StdFileEditing\\RequestDataFormats", {
        "": "Formularly JSON,PNG,SVG,CF_METAFILEPICT",
    }))
    entries.append(RegEntry(f"{progid}\\Protocol\\StdFileEditing\\SetDataFormats", {
        "": "Formularly JSON,Native",
    }))
    entries.append(RegEntry(f"{progid}\\Protocol\\StdFileEditing\\Verb\\0", {"": "Edit"}))
    entries.append(RegEntry(f"{progid}\\shell\\open\\command", {"": f'{quoted_exe} --open-object "%1"'}))

    versioned = f"{classes}\\{VERSIONED_PROG_ID}"
    entries.append(RegEntry(versioned, {"": "Formularly Equation"}))
    entries.append(RegEntry(f"{versioned}\\CLSID", {"": CLSID}))

    clsid_key = f"{classes}\\CLSID\\{CLSID}"
    entries.append(RegEntry(clsid_key, {"": "Formularly Equation"}))
    entries.append(RegEntry(f"{clsid_key}\\ProgID", {"": PROG_ID}))
    entries.append(RegEntry(f"{clsid_key}\\VersionIndependentProgID", {"": PROG_ID}))
    entries.append(RegEntry(f"{clsid_key}\\LocalServer32", {"": quoted_exe}))
    entries.append(RegEntry(f"{clsid_key}\\InProcHandler32", {"": "ole32.dll"}))
    entries.append(RegEntry(f"{clsid_key}\\MiscStatus", {"": "0"}))
    entries.append(RegEntry(f"{clsid_key}\\DefaultIcon", {"": icon}))
    entries.append(RegEntry(f"{clsid_key}\\Verb\\0", {"": "&Open,0,2"}))
    entries.append(RegEntry(f"{clsid_key}\\Verb\\1", {"": "&Edit,0,2"}))
    entries.append(RegEntry(f"{clsid_key}\\AuxUserType\\2", {"": "Equation"}))
    entries.append(RegEntry(f"{clsid_key}\\AuxUserType\\3", {"": f"Formularly {app_version} Equation"}))
    formats = (
        "Formularly JSON", "PNG", "SVG", "CF_METAFILEPICT",
        "MathML", "TeX Input Language",
    )
    for index, fmt in enumerate(formats):
        entries.append(RegEntry(f"{clsid_key}\\DataFormats\\GetSet\\{index}", {"": fmt}))

    # formularly:// URL protocol handler.
    protocol = f"{classes}\\{URL_SCHEME}"
    entries.append(RegEntry(protocol, {
        "": "URL:Formularly Equation Protocol",
        "URL Protocol": "",
    }))
    entries.append(RegEntry(f"{protocol}\\DefaultIcon", {"": icon}))
    entries.append(RegEntry(f"{protocol}\\shell\\open\\command", {"": f'{quoted_exe} --open-url "%1"'}))

    # .eqe files and the application capabilities advertised to Default Programs.
    entries.append(RegEntry(f"{classes}\\{FILE_EXTENSION}", {"": FILE_PROG_ID}))
    file_progid = f"{classes}\\{FILE_PROG_ID}"
    entries.append(RegEntry(file_progid, {
        "": "Formularly Equation",
        "FriendlyTypeName": "Formularly Equation",
    }))
    entries.append(RegEntry(f"{file_progid}\\DefaultIcon", {"": icon}))
    entries.append(RegEntry(f"{file_progid}\\shell\\open\\command", {"": f'{quoted_exe} "%1"'}))

    entries.append(RegEntry(CAPABILITIES_KEY, {
        "ApplicationName": APP_NAME,
        "ApplicationDescription": "Formularly equation editor",
        "ApplicationVersion": app_version,
    }))
    entries.append(RegEntry(f"{CAPABILITIES_KEY}\\FileAssociations", {FILE_EXTENSION: FILE_PROG_ID}))
    entries.append(RegEntry(f"{CAPABILITIES_KEY}\\UrlAssociations", {URL_SCHEME: URL_SCHEME}))

    entries.append(RegEntry(REGISTERED_APPS_KEY, {APP_NAME: r"Software\Formularly\Capabilities"}))
    return entries


def uninstall_entries() -> List[RegEntry]:
    """Entries that remove what :func:`install_entries` created.

    The ``Formularly`` value is deleted individually so other applications
    registered under ``RegisteredApplications`` are untouched.
    """
    classes = CLASSES_ROOT
    keys = [
        f"{classes}\\{VERSIONED_PROG_ID}",
        f"{classes}\\{PROG_ID}",
        f"{classes}\\CLSID\\{CLSID}",
        f"{classes}\\{URL_SCHEME}",
        f"{classes}\\{FILE_EXTENSION}",
        f"{classes}\\{FILE_PROG_ID}",
        r"HKEY_CURRENT_USER\Software\Formularly",
    ]
    entries = [RegEntry(key, delete_key=True) for key in keys]
    entries.append(RegEntry(REGISTERED_APPS_KEY, {APP_NAME: None}))
    return entries


def render_install(exe_path: str = DEFAULT_EXE, *, app_version: str = APP_VERSION) -> str:
    return render_reg(install_entries(exe_path, app_version=app_version))


def render_uninstall() -> str:
    return render_reg(uninstall_entries())


INSTALL_PS1 = r"""# Registers Formularly equation objects and the formularly:// protocol for the
# current user (no administrator rights required). Run from this folder:
#   powershell -ExecutionPolicy Bypass -File .\install-formularly.ps1
param(
    [string]$RegFile = (Join-Path $PSScriptRoot 'formularly.reg'),
    [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'
if ($Uninstall) {
    $target = Join-Path $PSScriptRoot 'formularly-uninstall.reg'
    & reg.exe import $target | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "reg.exe import failed with exit code $LASTEXITCODE" }
    Write-Host 'Formularly registration removed.'
    exit 0
}
if (-not (Test-Path -LiteralPath $RegFile)) { throw "Missing registry file: $RegFile" }
& reg.exe import $RegFile | Out-Null
if ($LASTEXITCODE -ne 0) { throw "reg.exe import failed with exit code $LASTEXITCODE" }
$progId = Get-ItemProperty -Path 'Registry::HKEY_CURRENT_USER\Software\Classes\Formularly.Equation' -ErrorAction SilentlyContinue
$handler = Get-ItemProperty -Path 'Registry::HKEY_CURRENT_USER\Software\Classes\formularly\shell\open\command' -ErrorAction SilentlyContinue
$clsid = Get-ItemProperty -Path 'Registry::HKEY_CURRENT_USER\Software\Classes\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}' -ErrorAction SilentlyContinue
if (-not $progId -or -not $handler -or -not $clsid) { throw 'Registration did not take effect' }
Write-Host 'Formularly registration installed for the current user.'
"""


def write_windows_artifacts(out_dir: "str | Path", exe_path: str = DEFAULT_EXE,
                            *, app_version: str = APP_VERSION) -> List[Path]:
    """Write ``formularly.reg``, ``formularly-uninstall.reg`` and the PowerShell helper."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written: List[Path] = []
    written.append(write_reg_file(out / "formularly.reg", render_install(exe_path, app_version=app_version)))
    written.append(write_reg_file(out / "formularly-uninstall.reg", render_uninstall()))
    ps1 = out / "install-formularly.ps1"
    atomic_write_text(ps1, INSTALL_PS1, mode=0o644, newline="\r\n")
    written.append(ps1)
    return written


# -- parser (used by tests and the `register --verify` inspection) ----------

def decode_reg_bytes(data: bytes) -> str:
    if data.startswith(b"\xff\xfe"):
        return data[2:].decode("utf-16-le")
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8")
    return data.decode("utf-16-le")


def parse_reg(text: str) -> List[RegEntry]:
    """Parse the subset of ``.reg`` produced by this module."""
    entries: List[RegEntry] = []
    current: Optional[RegEntry] = None
    in_section = False
    for raw_line in text.replace("\r\n", "\n").split("\n"):
        line = raw_line.strip()
        if not line or line.startswith(";"):
            continue
        if line == REG_HEADER or line.startswith("Windows Registry Editor"):
            continue
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1]
            delete = name.startswith("-")
            if delete:
                name = name[1:]
            current = RegEntry(name, delete_key=delete)
            entries.append(current)
            in_section = True
            continue
        if not in_section or current is None:
            raise RegistryError(f"Value outside a key: {line}")
        name, value = _parse_value(line)
        current.values[name] = value
    return entries


def _parse_value(line: str) -> Tuple[str, Optional[str]]:
    if line.startswith("@"):
        name = ""
        rest = line[1:].lstrip()
        if not rest.startswith("="):
            raise RegistryError(f"Missing '=' in value line: {line}")
        rest = rest[1:].strip()
    elif line.startswith('"'):
        match = re.match(r'"((?:[^"\\]|\\.)*)"\s*=\s*(.*)$', line)
        if not match:
            raise RegistryError(f"Malformed value name: {line}")
        name = match.group(1).replace('\\"', '"').replace("\\\\", "\\")
        rest = match.group(2).strip()
    else:
        raise RegistryError(f"Malformed value line: {line}")
    if rest == "-":
        return name, None
    if rest.startswith('"') and rest.endswith('"'):
        body = rest[1:-1]
        return name, body.replace('\\"', '"').replace("\\\\", "\\")
    if rest.startswith("dword:"):
        return name, rest
    raise RegistryError(f"Unsupported registry value: {line}")


def entries_by_key(entries: Iterable[RegEntry]) -> Dict[str, Dict[str, Optional[str]]]:
    return {entry.key: dict(entry.values) for entry in entries}
