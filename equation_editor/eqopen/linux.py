"""Linux desktop registration artifacts: ``.desktop`` handlers and MIME info.

Linux has no desktop Word or PowerPoint; the Office path is Word/PowerPoint
for the web in a browser, where the link flow uses the local HTTP service.
The same ``formularly://`` links produced by the add-ins should still open
the Formularly app on a Linux desktop, so the generated files register a URL
scheme handler and a MIME type for ``.eqe``/``.fqeq`` equation files with
``xdg-mime`` and ``update-desktop-database``.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import List
from xml.sax.saxutils import escape as xml_escape

from .settings import atomic_write_text

URL_SCHEME = "formularly"
MIME_TYPE = "application/vnd.formularly.equation+json"
URL_HANDLER_DESKTOP = "formularly-url-handler.desktop"
APP_DESKTOP = "formularly.desktop"
MIME_FILE = "formularly.xml"
DEFAULT_EXE = "/usr/local/bin/formularly-open"

_RESERVED = set(" \t\n\"'\\><~|&;$*?#()`")


def quote_exec_arg(value: str) -> str:
    """Quote one argument for a ``.desktop`` ``Exec=`` line."""
    if not isinstance(value, str) or not value:
        raise ValueError("Exec argument must be a non-empty string")
    if any(ch in value for ch in ("\n", "\r", "\x00")):
        raise ValueError("Exec argument contains control characters")
    escaped = value.replace("%", "%%")
    needs_quote = any(ch in _RESERVED for ch in value)
    if not needs_quote:
        return escaped
    escaped = escaped.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$")
    return f'"{escaped}"'


def build_url_handler_desktop(exe_path: str = DEFAULT_EXE) -> str:
    exe = quote_exec_arg(exe_path)
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.5",
        "Name=Formularly Equation Link Handler",
        "Comment=Open Formularly equations from formularly:// links",
        f"Exec={exe} --open-url %u",
        "Icon=formularly",
        "Terminal=false",
        "NoDisplay=true",
        "StartupNotify=false",
        "Categories=Education;Science;Math;",
        f"MimeType=x-scheme-handler/{URL_SCHEME};{MIME_TYPE};",
        "",
    ])


def build_app_desktop(exe_path: str = DEFAULT_EXE) -> str:
    exe = quote_exec_arg(exe_path)
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.5",
        "Name=Formularly",
        "GenericName=Equation Editor",
        "Comment=WYSIWYG mathematical and chemical equation editor",
        f"Exec={exe} %U",
        "Icon=formularly",
        "Terminal=false",
        "StartupNotify=true",
        "Categories=Education;Science;Math;",
        f"MimeType={MIME_TYPE};",
        "",
    ])


def build_mime_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">\n'
        f'  <mime-type type="{MIME_TYPE}">\n'
        '    <comment>Formularly equation</comment>\n'
        '    <sub-class-of type="application/json"/>\n'
        '    <generic-icon name="x-office-drawing"/>\n'
        '    <glob pattern="*.eqe"/>\n'
        '    <glob pattern="*.fqeq"/>\n'
        '    <magic priority="50">\n'
        '      <match type="string" value="equation-editor" offset="0:256"/>\n'
        '    </magic>\n'
        '  </mime-type>\n'
        '</mime-info>\n'
    )


INSTALL_SH = r"""#!/bin/sh
# Registers Formularly URL links and equation files for the current user.
# No administrator rights are required; files go under $XDG_DATA_HOME
# (default ~/.local/share).
set -eu
SELF_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APPS="$DATA_HOME/applications"
MIME_DIR="$DATA_HOME/mime"
MIME_PACKAGES="$MIME_DIR/packages"

mkdir -p "$APPS" "$MIME_PACKAGES"
cp "$SELF_DIR/formularly-url-handler.desktop" "$APPS/formularly-url-handler.desktop"
cp "$SELF_DIR/formularly.desktop" "$APPS/formularly.desktop"
cp "$SELF_DIR/formularly.xml" "$MIME_PACKAGES/formularly.xml"

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPS" >/dev/null 2>&1 || true
fi
if command -v update-mime-database >/dev/null 2>&1; then
    update-mime-database "$MIME_DIR" >/dev/null 2>&1 || true
fi
if command -v xdg-mime >/dev/null 2>&1; then
    xdg-mime default formularly-url-handler.desktop x-scheme-handler/formularly
    xdg-mime default formularly-url-handler.desktop application/vnd.formularly.equation+json
else
    echo "xdg-mime was not found; install xdg-utils to set the default handler." >&2
fi
echo "Formularly handlers installed under $DATA_HOME."
"""

UNINSTALL_SH = r"""#!/bin/sh
# Removes the per-user Formularly desktop and MIME registrations.
set -eu
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APPS="$DATA_HOME/applications"
MIME_DIR="$DATA_HOME/mime"
rm -f "$APPS/formularly-url-handler.desktop" "$APPS/formularly.desktop" "$MIME_DIR/packages/formularly.xml"
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPS" >/dev/null 2>&1 || true
fi
if command -v update-mime-database >/dev/null 2>&1; then
    update-mime-database "$MIME_DIR" >/dev/null 2>&1 || true
fi
echo "Formularly desktop registrations removed."
"""


def validate_desktop_entry(text: str) -> List[str]:
    """Return a list of desktop-entry problems; an empty list means valid."""
    errors: List[str] = []
    lines = text.splitlines()
    if not lines or lines[0].strip() != "[Desktop Entry]":
        errors.append("first line must be [Desktop Entry]")
        return errors
    seen = {}
    for number, raw in enumerate(lines[1:], start=2):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if raw.startswith("["):
            errors.append(f"line {number}: unexpected group header")
            continue
        if "=" not in raw:
            errors.append(f"line {number}: missing '='")
            continue
        key, value = raw.split("=", 1)
        if key != key.strip() or value != value.strip():
            errors.append(f"line {number}: spaces around '=' are not allowed")
        if not re.match(r"^[A-Za-z0-9-]+$", key):
            errors.append(f"line {number}: invalid key {key!r}")
        if key in seen:
            errors.append(f"line {number}: duplicate key {key!r}")
        seen[key] = value
        if "\x00" in value:
            errors.append(f"line {number}: NUL in value")
    for required in ("Type", "Name", "Exec"):
        if required not in seen or not seen[required]:
            errors.append(f"missing required key {required}")
    if seen.get("Type") not in (None, "Application"):
        errors.append("Type must be Application")
    exec_value = seen.get("Exec", "")
    if exec_value and not re.search(r"%[uUfF]", exec_value):
        errors.append("Exec must contain a %u/%U/%f/%F field code")
    if "%" in exec_value:
        # Every literal percent must be %%, unless part of a recognised field code.
        stripped = re.sub(r"%[uUfFdDnNickvm]", "", exec_value)
        stripped = stripped.replace("%%", "")
        if "%" in stripped:
            errors.append("Exec contains an unknown field code")
    mime = seen.get("MimeType")
    if mime is not None and mime and not mime.endswith(";"):
        errors.append("MimeType must end with ';'")
    return errors


def write_linux_artifacts(out_dir: "str | Path", exe_path: str = DEFAULT_EXE) -> List[Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written: List[Path] = []
    written.append(atomic_write_text(out / URL_HANDLER_DESKTOP, build_url_handler_desktop(exe_path), mode=0o644))
    written.append(atomic_write_text(out / APP_DESKTOP, build_app_desktop(exe_path), mode=0o644))
    written.append(atomic_write_text(out / MIME_FILE, build_mime_xml(), mode=0o644))
    written.append(atomic_write_text(out / "install-linux.sh", INSTALL_SH, mode=0o755))
    written.append(atomic_write_text(out / "uninstall-linux.sh", UNINSTALL_SH, mode=0o755))
    return written
