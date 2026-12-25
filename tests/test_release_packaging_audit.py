#!/usr/bin/env python3
"""Unit tests for packaging_audit.py.

The tests build small synthetic package trees and zip archives in temporary
directories, so they run on Windows, macOS and Linux without touching the
project checkout.
"""
from __future__ import annotations

import importlib.util
import io
import json
import plistlib
import struct
import subprocess
import tarfile
import sys
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CANDIDATES = [HERE / "packaging_audit.py", HERE.parent / "scripts" / "audit_packaging.py"]
MODULE_PATH = next((path for path in CANDIDATES if path.exists()), None)
if MODULE_PATH is None:  # pragma: no cover - only when tests are moved without the script
    raise SystemExit("packaging_audit.py not found next to the tests or in scripts/")
SPEC = importlib.util.spec_from_file_location("packaging_audit", MODULE_PATH)
pa = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules["packaging_audit"] = pa
SPEC.loader.exec_module(pa)


def png_bytes(width: int, height: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", width, height) + b"\x08\x06\x00\x00\x00\x00\x00\x00\x00"


def zip_bytes(entries: dict[str, str | bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content.encode("utf-8") if isinstance(content, str) else content)
    return buffer.getvalue()


def make_deb(version: str = "0.4.1.0") -> bytes:
    control = f"Package: formularly\nVersion: {version}\nArchitecture: all\nDescription: Equation editor\n".encode("utf-8")
    control_tar = io.BytesIO()
    with tarfile.open(fileobj=control_tar, mode="w:gz") as archive:
        info = tarfile.TarInfo("./control")
        info.size = len(control)
        archive.addfile(info, io.BytesIO(control))
    data_tar = io.BytesIO()
    with tarfile.open(fileobj=data_tar, mode="w:gz") as archive:
        for name, payload in (
            ("./usr/lib/formularly/formularly", b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 32),
            ("./usr/lib/formularly/app/index.html", b"<html></html>\n"),
            ("./usr/share/doc/formularly/README.md", b"Formularly\n"),
        ):
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))

    def ar_entry(name: str, payload: bytes) -> bytes:
        header = f"{name:<16}{0:<12}{0:<6}{0:<6}{'100644':<8}{len(payload):<10}`\n".encode("ascii")
        return header + payload + (b"\n" if len(payload) % 2 else b"")

    return b"!<arch>\n" + ar_entry("debian-binary", b"2.0\n") + ar_entry("control.tar.gz", control_tar.getvalue()) + ar_entry("data.tar.gz", data_tar.getvalue())


def manifest_xml(host: str, version: str = "0.4.1.0", app_id: str | None = None, drop_resid: str | None = None,
                 source_override: str | None = None, icon_size: int = 16) -> str:
    app_id = app_id or ("2f4c8e2a-6b1d-4c7f-9a3e-5d8b1c2f7e01" if host == "word-addin" else "8b6d4a10-3e2f-4d91-8c75-1a9f2b6e4d03")
    host_type = "Document" if host == "word-addin" else "Presentation"
    display = "Formularly for Word" if host == "word-addin" else "Formularly for PowerPoint"
    source = source_override or f"https://localhost:8443/office/{host}/taskpane.html"
    strings = {
        "GetStarted.Title": "Ready",
        "GetStarted.Description": "Use the pane",
        "Group.Label": "Formularly",
        "Tab.Label": "Equations",
        "Insert.Label": "Insert",
        "Insert.Desc": "Insert an equation",
        "Edit.Label": "Edit",
        "Edit.Desc": "Edit an equation",
        "Calculate.Label": "Calculate",
        "Calculate.Desc": "Calculate",
    }
    if drop_resid:
        strings.pop(drop_resid, None)
    short = "\n".join(f'        <bt:String id="{key}" DefaultValue="{value}"/>' for key, value in strings.items())
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<OfficeApp xmlns="http://schemas.microsoft.com/office/appforoffice/1.1"
           xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
           xmlns:bt="http://schemas.microsoft.com/office/officeappbasictypes/1.0"
           xsi:type="TaskPaneApp">
  <Id>{app_id}</Id>
  <Version>{version}</Version>
  <ProviderName>Formularly Contributors</ProviderName>
  <DefaultLocale>en-US</DefaultLocale>
  <DisplayName DefaultValue="{display}"/>
  <Description DefaultValue="Insert and edit equations."/>
  <IconUrl DefaultValue="https://localhost:8443/office/{host}/assets/icon-32.png"/>
  <HighResolutionIconUrl DefaultValue="https://localhost:8443/office/{host}/assets/icon-64.png"/>
  <SupportUrl DefaultValue="https://localhost:8443/"/>
  <AppDomains>
    <AppDomain>https://localhost:8443</AppDomain>
    <AppDomain>https://127.0.0.1:8443</AppDomain>
  </AppDomains>
  <Hosts>
    <Host Name="{host_type}"/>
  </Hosts>
  <DefaultSettings>
    <SourceLocation DefaultValue="{source}"/>
  </DefaultSettings>
  <Permissions>ReadWriteDocument</Permissions>
  <VersionOverrides xmlns="http://schemas.microsoft.com/office/taskpaneappversionoverrides" xsi:type="VersionOverridesV1_0">
    <Hosts>
      <Host xsi:type="{host_type}">
        <DesktopFormFactor>
          <GetStarted>
            <Title resid="GetStarted.Title"/>
            <Description resid="GetStarted.Description"/>
            <LearnMoreUrl resid="GetStarted.LearnMoreUrl"/>
          </GetStarted>
          <FunctionFile resid="Commands.Url"/>
          <ExtensionPoint xsi:type="PrimaryCommandSurface">
            <CustomTab id="TabEqe">
              <Group id="Eqe.Group">
                <Label resid="Group.Label"/>
                <Icon>
                  <bt:Image size="16" resid="Icon.16"/>
                  <bt:Image size="32" resid="Icon.32"/>
                  <bt:Image size="80" resid="Icon.80"/>
                </Icon>
                <Control xsi:type="Button" id="Eqe.Insert">
                  <Label resid="Insert.Label"/>
                  <Supertip>
                    <Title resid="Insert.Label"/>
                    <Description resid="Insert.Desc"/>
                  </Supertip>
                  <Icon>
                    <bt:Image size="16" resid="Icon.16"/>
                    <bt:Image size="32" resid="Icon.32"/>
                    <bt:Image size="80" resid="Icon.80"/>
                  </Icon>
                  <Action xsi:type="ShowTaskpane">
                    <TaskpaneId>EqeTaskpane</TaskpaneId>
                    <SourceLocation resid="Taskpane.Url"/>
                  </Action>
                </Control>
              </Group>
              <Label resid="Tab.Label"/>
            </CustomTab>
          </ExtensionPoint>
        </DesktopFormFactor>
      </Host>
    </Hosts>
    <Resources>
      <bt:Images>
        <bt:Image id="Icon.16" DefaultValue="https://localhost:8443/office/{host}/assets/icon-16.png"/>
        <bt:Image id="Icon.32" DefaultValue="https://localhost:8443/office/{host}/assets/icon-32.png"/>
        <bt:Image id="Icon.64" DefaultValue="https://localhost:8443/office/{host}/assets/icon-64.png"/>
        <bt:Image id="Icon.80" DefaultValue="https://localhost:8443/office/{host}/assets/icon-80.png"/>
      </bt:Images>
      <bt:Urls>
        <bt:Url id="Commands.Url" DefaultValue="https://localhost:8443/office/{host}/commands.html"/>
        <bt:Url id="Taskpane.Url" DefaultValue="{source}"/>
        <bt:Url id="GetStarted.LearnMoreUrl" DefaultValue="https://localhost:8443/"/>
      </bt:Urls>
      <bt:ShortStrings>
{short}
      </bt:ShortStrings>
      <bt:LongStrings>
        <bt:String id="GetStarted.Description" DefaultValue="Use the pane"/>
      </bt:LongStrings>
    </Resources>
  </VersionOverrides>
</OfficeApp>
"""


def _icon_files(host: str) -> dict[str, bytes]:
    return {f"office/{host}/assets/icon-{size}.png": png_bytes(size, size) for size in (16, 32, 64, 80)}


def version_files(version: str = "0.4.1.0") -> dict[str, str | bytes]:
    files: dict[str, str | bytes] = {
        "pyproject.toml": (
            "[build-system]\nrequires = [\"setuptools>=68\"]\nbuild-backend = \"setuptools.build_meta\"\n\n"
            "[project]\nname = \"formularly\"\nversion = \"" + version + "\"\n"
            "description = \"Equation editor\"\nreadme = \"README.md\"\nrequires-python = \">=3.10\"\n"
            "license = { text = \"MIT\" }\ndependencies = [\"sympy>=1.12\"]\n\n[project.optional-dependencies]\ndev = [\"pytest>=8\"]\n\n"
            "[project.scripts]\nequation-editor = \"equation_editor.__main__:main\"\n\n"
            "[tool.setuptools.packages.find]\ninclude = [\"equation_editor*\"]\n"
        ),
        "README.md": "# Formularly\n",
        "package.json": json.dumps({"name": "formularly", "version": version, "type": "module", "license": "MIT", "engines": {"node": ">=20"}, "scripts": {}}, indent=2),
        "desktop/package.json": json.dumps({"name": "equation-editor-desktop", "version": version, "main": "main.js", "build": {}}, indent=2),
        "equation_editor/__init__.py": f"__version__ = '{version}'\n",
        "equation_editor/__main__.py": "def main():\n    return 0\n",
        "equation_editor/eqbridge/__init__.py": f"__version__ = '{version}'\n",
        "equation_editor/eqgraph/mcp.py": f"SERVER_VERSION = '{version}'\n",
        "equation_editor/handwriting_pipeline/__init__.py": f"__version__ = '{version}'\n",
        "equation_editor/handwriting_pipeline/providers.py": f"PROVIDER_VERSION = '{version}'\n",
        "equation_editor/latexcodec/__init__.py": f"__version__ = '{version}'\n",
        "equation_editor/latexcodec/cli.py": f'parser.add_argument("--version", action="version", version="latexcodec {version}")\n',
        "equation_editor/latexcodec/mcp_handlers.py": f"SERVER_VERSION = '{version}'\n",
        "equation_editor/mcp_server.py": f"SERVER_VERSION = '{version}'\n",
        "equation_editor/calc_engine.py": f"VERSION = '{version}'\n",
        "equation_editor/kinetics.py": f"KINETICS_VERSION = '{version}'\n",
        "equation_editor/oxidation.py": f"__version__ = '{version}'\n",
        "equation_editor/reaction_predict.py": f"__version__ = '{version}'\n",
        "app/js/core/calc-engine.js": f"export const VERSION = '{version}';\n",
        "app/js/core/kinetics.js": f"export const KINETICS_VERSION = '{version}';\n",
        "app/js/core/reaction-predict.js": f"export const VERSION = '{version}';\n",
        "app/js/core/reaction.js": f"export const REACTION_ENGINE_VERSION = '{version}';\n",
        "app/js/ui/calculator-keypad.js": f"export const KEYPAD_VERSION = '{version}';\n",
        "app/sw.js": f"const CACHE = 'formularly-v{version}';\n",
        "app/index.html": f"<footer><span>v{version} · MIT License</span></footer>\n",
        "office/word-addin/manifest.xml": manifest_xml("word-addin", version),
        "office/powerpoint-addin/manifest.xml": manifest_xml("powerpoint-addin", version),
        "integrations/libreoffice/description.xml": (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<description xmlns="http://openoffice.org/extensions/description/2006">\n'
            '  <identifier value="org.equationeditor.libreoffice"/>\n'
            f'  <version value="{version}"/>\n'
            '  <extension-description><src lang="en" xlink:href="README.md" xmlns:xlink="http://www.w3.org/1999/xlink"/></extension-description>\n'
            '</description>\n'
        ),
    }
    return files


def good_project_files(version: str = "0.4.1.0") -> dict[str, str | bytes]:
    files = version_files(version)
    files.update({
        "LICENSE": "MIT\n",
        "THIRD_PARTY_NOTICES.md": "Notices\n",
        "requirements.txt": "sympy>=1.12\n",
        "requirements-dev.txt": "-r requirements.txt\npytest>=8\n",
        "Makefile": "serve:\n\tpython -m equation_editor serve --port 8000\n\nhttps:\n\tpython -m equation_editor serve --https --host 127.0.0.1 --port 8443\n",
        ".gitignore": "node_modules/\n.venv/\n__pycache__/\n*.pyc\n.pytest_cache/\nbuild/\ndist/desktop/\n*.egg-info/\n.work/\n",
        "package.json": json.dumps({
            "name": "formularly", "version": version, "private": True, "type": "module", "license": "MIT",
            "engines": {"node": ">=20"},
            "scripts": {"serve": "python -m equation_editor serve --port 8000", "test:js": "node --test tests/js/*.test.mjs"},
        }, indent=2),
        "desktop/package.json": json.dumps({
            "name": "equation-editor-desktop", "version": version, "main": "main.js",
            "build": {
                "appId": "org.equationeditor.desktop", "productName": "Formularly",
                "artifactName": "Formularly-${version}-${os}-${arch}.${ext}",
                "files": ["main.js", "preload.js", "package.json"],
                "extraResources": [
                    {"from": "../app", "to": "app"},
                    {"from": "../equation_editor", "to": "equation_editor"},
                    {"from": "../data", "to": "data"},
                    {"from": "../office", "to": "office"},
                ],
                "protocols": [{"name": "Formularly", "schemes": ["formularly"]}],
                "fileAssociations": [{"ext": "eqe", "name": "Formularly Equation"}],
                "linux": {"target": ["AppImage", "deb"], "category": "Education", "icon": "../app/assets/icons/icon-512.png"},
                "win": {"target": ["nsis", "portable"]},
                "mac": {"target": ["dmg", "zip"], "category": "public.app-category.education"},
            },
        }, indent=2),
        "desktop/main.js": (
            "const { app, BrowserWindow } = require('electron');\n"
            "const path = require('node:path');\n"
            "app.requestSingleInstanceLock();\n"
            "app.setAsDefaultProtocolClient('formularly');\n"
            "app.on('second-instance', () => {});\n"
            "app.on('open-file', () => {});\n"
            "const resources = process.resourcesPath;\n"
            "const python = process.platform === 'win32' ? 'python' : 'python3';\n"
            "spawn(python, ['-m', 'equation_editor'], { windowsHide: true });\n"
            "const file = process.argv.find(a => a.endsWith('.eqe'));\n"
        ),
        "desktop/preload.js": "const { contextBridge } = require('electron');\ncontextBridge.exposeInMainWorld('desktop', {});\n",
        "app/assets/icons/icon-512.png": png_bytes(512, 512),
        "app/assets/icons/icon-192.png": png_bytes(192, 192),
        "app/js/core/latex.js": "export function parseLatex() { return {}; }\n",
        "app/js/core/render.js": "export function render() {}\n",
        "app/js/core/metrics.js": "export const metrics = {};\n",
        "app/js/core/ast.js": "export const A = {};\n",
        "app/js/core/chemistry.js": "export const chem = {};\n",
        "app/js/core/omml.js": "export const omml = {};\n",
        "data/presets/default.eqp": "{}\n",
        "equation_editor/server.py": (
            "from pathlib import Path\n"
            "ROOT = Path(__file__).resolve().parent.parent\n"
            "APP_DIR = ROOT / 'app'\n"
            "PRESETS_DIR = ROOT / 'data' / 'presets'\n"
            "OFFICE_DIR = ROOT / 'office'\n"
            "def make_server(use_https=False):\n"
            "    if use_https:\n"
            "        ctx.load_cert_chain(certfile=cert, keyfile=key)\n"
            "def _ensure_cert():\n"
            "    cert_dir = Path.home() / '.config' / 'formularly' / 'certs'\n"
        ),
        "equation_editor/__main__.py": (
            "import argparse\nimport sys\n"
            "def main(argv=None):\n"
            "    for stream in (sys.stdout, sys.stderr):\n"
            "        stream.reconfigure(errors='replace')\n"
            "    ap = argparse.ArgumentParser()\n"
            "    sub = ap.add_subparsers(dest='cmd')\n"
            "    s = sub.add_parser('serve')\n"
            "    s.add_argument('--host', default='127.0.0.1')\n"
            "    s.add_argument('--port', type=int, default=8000)\n"
            "    s.add_argument('--https', action='store_true')\n"
            "    return 0\n"
        ),
        "office/word-addin/taskpane.html": '<link rel="stylesheet" href="../shared/taskpane.css"><script type="module" src="taskpane.js"></script>\n',
        "office/word-addin/taskpane.js": "import { renderPreview } from '../shared/preview.js';\n",
        "office/word-addin/commands.html": '<script src="https://appsforoffice.microsoft.com/lib/1/hosted/office.js"></script>\n',
        "office/word-addin/commands.js": "// commands\n",
        "office/powerpoint-addin/taskpane.html": '<link rel="stylesheet" href="../shared/taskpane.css"><script type="module" src="taskpane.js"></script>\n',
        "office/powerpoint-addin/taskpane.js": "import { renderPreview } from '../shared/preview.js';\n",
        "office/powerpoint-addin/commands.html": '<script src="https://appsforoffice.microsoft.com/lib/1/hosted/office.js"></script>\n',
        "office/powerpoint-addin/commands.js": "// commands\n",
        "office/shared/taskpane.css": "body { color: #111; }\n",
        "office/shared/preview.js": "import { parseLatex } from '../../app/js/core/latex.js';\nexport function renderPreview() { return parseLatex; }\n",
        "integrations/libreoffice/Addons.xcu": '<?xml version="1.0"?><oor:items xmlns:oor="http://openoffice.org/2001/registry"/>\n',
        "integrations/libreoffice/META-INF/manifest.xml": '<?xml version="1.0"?><manifest:manifest xmlns:manifest="http://openoffice.org/2001/manifest"><manifest:file-entry manifest:full-path="description.xml"/><manifest:file-entry manifest:full-path="Addons.xcu"/><manifest:file-entry manifest:full-path="README.md"/><manifest:file-entry manifest:full-path="Scripts/python/equation_editor_uno.py"/></manifest:manifest>\n',
        "integrations/libreoffice/README.md": "LibreOffice extension\n",
        "integrations/libreoffice/Scripts/python/equation_editor_uno.py": "def insert():\n    return None\n",
        "integrations/google-docs/appsscript.json": json.dumps({"timeZone": "Etc/UTC", "runtimeVersion": "V8", "exceptionLogging": "STACKDRIVER", "oauthScopes": ["https://www.googleapis.com/auth/documents.currentonly"]}),
        "integrations/google-docs/Code.gs": "function onOpen() {}\n",
        "integrations/google-docs/Sidebar.html": "<div>Formularly</div>\n",
        "integrations/vsto/README.md": "VSTO add-in source\n",
        "docs/TESTING.md": "Test commands\n",
        "docs/LIMITATIONS.md": "Limits\n",
        "docs/WORD-POWERPOINT.md": "Word and PowerPoint\n",
        "tests/js/sample.test.mjs": "// test\n",
        "examples/quadratic-formula.eqe": json.dumps({"format": "equation-editor", "version": 1, "latex": "x=1"}),
        "examples/quadratic-formula.tex": "$$x=1$$\n",
    })
    for host in ("word-addin", "powerpoint-addin"):
        files.update(_icon_files(host))
    docx = io.BytesIO()
    with zipfile.ZipFile(docx, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document xmlns:w='x'/>")
    files["examples/quadratic-formula.docx"] = docx.getvalue()
    files["examples/equation-samples.docx"] = docx.getvalue()
    pptx = io.BytesIO()
    with zipfile.ZipFile(pptx, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("ppt/presentation.xml", "<p:presentation xmlns:p='x'/>")
    files["examples/equation-samples.pptx"] = pptx.getvalue()
    return files


class AuditTestCase(unittest.TestCase):
    def make_tree(self, files: dict[str, str | bytes], target: str = "0.4.1.0", layout: str = "repo", **options):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        modes = options.pop("modes", {}) or {}
        for rel, content in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                path.write_bytes(content)
            else:
                path.write_text(content, encoding="utf-8", newline="")
            if rel in modes:
                path.chmod(modes[rel])
        snap = pa.snapshot_dir(root)
        self.addCleanup(snap.close)
        previous = options.pop("previous_version", "")
        opts = pa.Options(target_version=target, previous_version=previous, layout=layout, **options)
        return pa.Context(snap, opts, str(root)), root

    def make_zip(self, entries: dict[str, str | bytes], modes: dict[str, int] | None = None, duplicate: list[str] | None = None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        archive = Path(tmp.name) / "release.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, content in entries.items():
                data = content.encode("utf-8") if isinstance(content, str) else content
                info = zipfile.ZipInfo(name)
                mode_value = (modes or {}).get(name, 0o644)
                info.external_attr = 0x20 if mode_value == 0 else ((mode_value & 0o7777) << 16)
                zf.writestr(info, data)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                for name in duplicate or []:
                    zf.writestr(name, b"duplicate")
        snap = pa.snapshot_zip(archive)
        self.addCleanup(snap.close)
        return snap, archive

    def context_for_zip(self, snap, archive: Path, target: str = "0.4.1.0", **options):
        opts = pa.Options(target_version=target, previous_version="", layout="delivery", **options)
        return pa.Context(snap, opts, str(archive))

    def run_check(self, ctx, check_id: str):
        chk = next(item for item in pa.REGISTRY if item.id == check_id)
        return list(chk.fn(ctx))

    def statuses(self, findings):
        return {finding.status for finding in findings}

    def assert_has(self, findings, status: str, text: str):
        for finding in findings:
            if finding.status == status and text.lower() in finding.message.lower():
                return finding
        self.fail(f"no {status} finding containing {text!r} in {[(f.status, f.message) for f in findings]}")

    # -- version metadata -------------------------------------------------

    def test_version_authoritative_pass_and_mismatch(self):
        ctx, _root = self.make_tree(version_files("0.4.1.0"))
        findings = self.run_check(ctx, "version.authoritative")
        self.assertEqual(self.statuses(findings), {"PASS"}, [f.message for f in findings if f.status != "PASS"])
        files = version_files("0.4.1.0")
        files["package.json"] = files["package.json"].replace("0.4.1.0", "0.2.0.0")
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "version.authoritative")
        finding = self.assert_has(findings, "FAIL", "package.json version is 0.2.0.0")
        self.assertEqual(finding.path, "package.json")

    def test_version_authoritative_missing_required_file(self):
        files = version_files("0.4.1.0")
        del files["office/word-addin/manifest.xml"]
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "version.authoritative")
        self.assert_has(findings, "FAIL", "office/word-addin/manifest.xml Version is missing")

    def test_version_stale_references(self):
        files = version_files("0.4.1.0")
        files["app/legacy.js"] = "// changed in 0.2.0.0\n"
        ctx, _root = self.make_tree(files, previous_version="0.2.0.0")
        findings = self.run_check(ctx, "version.stale_references")
        finding = self.assert_has(findings, "WARN", "0.2.0.0")
        self.assertEqual(finding.path, "app/legacy.js")
        ctx, _root = self.make_tree(files, previous_version="")
        self.assertEqual(self.statuses(self.run_check(ctx, "version.stale_references")), {"SKIP"})

    # -- Python and Node metadata -----------------------------------------

    def test_pyproject_entry_point_and_package_data(self):
        files = version_files("0.4.1.0")
        files["equation_editor/eqrender/fonts/STIX.ttf"] = b"font"
        files["pyproject.toml"] = files["pyproject.toml"].replace(
            "[tool.setuptools.packages.find]",
            "[tool.setuptools.package-data]\n\"equation_editor.eqrender\" = [\"fonts/*\", \"*.txt\"]\n\n[tool.setuptools.packages.find]",
        )
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "meta.pyproject")
        self.assert_has(findings, "WARN", "*.txt")
        self.assertFalse([f for f in findings if f.status == "FAIL"], [f.message for f in findings])
        files["pyproject.toml"] = files["pyproject.toml"].replace(
            "equation_editor.__main__:main", "equation_editor.__main__:missing_entry"
        )
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "meta.pyproject")
        self.assert_has(findings, "FAIL", "missing_entry")

    def test_requirements_parity_and_portable_lines(self):
        files = version_files("0.4.1.0")
        files["requirements.txt"] = "sympy>=1.12\nfonttools>=4.40\n"
        files["requirements-dev.txt"] = "-r requirements.txt\npytest>=8\n"
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "meta.requirements")
        self.assert_has(findings, "WARN", "fonttools")
        self.assertFalse([f for f in findings if f.status == "FAIL"], [f.message for f in findings])
        files["requirements.txt"] = "sympy>=1.12\nsympy>=1.12\npkg @ https://example.invalid/pkg.whl\n"
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "meta.requirements")
        self.assert_has(findings, "FAIL", "non-index requirement")
        self.assert_has(findings, "WARN", "duplicate requirement")

    def test_package_json_scripts_portability_and_missing_files(self):
        files = version_files("0.4.1.0")
        files["package.json"] = json.dumps({
            "name": "formularly", "version": "0.4.1.0", "type": "module", "license": "MIT",
            "engines": {"node": ">=20"},
            "scripts": {
                "serve": "python3 -m equation_editor serve",
                "test:js": "node --test tests/js/*.test.mjs",
                "broken": "node scripts/missing.mjs",
                "test": "bash scripts/run_tests.sh",
            },
        })
        files["tests/js/sample.test.mjs"] = "// test\n"
        files["scripts/run_tests.sh"] = "#!/usr/bin/env bash\nset -euo pipefail\n"
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "meta.package_json")
        self.assert_has(findings, "FAIL", "calls python3 literally")
        self.assert_has(findings, "FAIL", "scripts/missing.mjs")
        self.assert_has(findings, "WARN", "requires bash")
        self.assertFalse([f for f in findings if f.status == "FAIL" and "*.test.mjs" in f.message])

    def test_desktop_build_requires_runtime_resources(self):
        files = good_project_files()
        desktop = json.loads(files["desktop/package.json"])
        desktop["build"]["extraResources"] = [item for item in desktop["build"]["extraResources"] if item["to"] != "office"]
        files["desktop/package.json"] = json.dumps(desktop)
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "meta.desktop_build")
        self.assert_has(findings, "FAIL", "extraResources omits office/")
        desktop["build"]["extraResources"].append({"from": "../office", "to": "office"})
        files["desktop/package.json"] = json.dumps(desktop)
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "meta.desktop_build")
        self.assertFalse([f for f in findings if f.status == "FAIL"], [f.message for f in findings])

    # -- Office and integrations ------------------------------------------

    def test_office_manifest_validation(self):
        files = good_project_files()
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "meta.office_manifests")
        self.assertFalse([f for f in findings if f.status == "FAIL"], [f.message for f in findings])

        bad = good_project_files()
        bad["office/word-addin/manifest.xml"] = manifest_xml("word-addin", drop_resid="Group.Label")
        ctx, _root = self.make_tree(bad)
        findings = self.run_check(ctx, "meta.office_manifests")
        self.assert_has(findings, "FAIL", "undefined resid")
        self.assert_has(findings, "FAIL", "Group.Label")

        bad = good_project_files()
        bad["office/word-addin/manifest.xml"] = manifest_xml("word-addin", source_override="https://localhost:8443/office/word-addin/missing.html")
        ctx, _root = self.make_tree(bad)
        findings = self.run_check(ctx, "meta.office_manifests")
        self.assert_has(findings, "FAIL", "maps to missing file")

        bad = good_project_files()
        bad["office/powerpoint-addin/manifest.xml"] = manifest_xml("powerpoint-addin", app_id="2f4c8e2a-6b1d-4c7f-9a3e-5d8b1c2f7e01")
        ctx, _root = self.make_tree(bad)
        findings = self.run_check(ctx, "meta.office_manifests")
        self.assert_has(findings, "FAIL", "duplicates")

        bad = good_project_files()
        bad["office/word-addin/assets/icon-16.png"] = png_bytes(32, 32)
        ctx, _root = self.make_tree(bad)
        findings = self.run_check(ctx, "meta.office_manifests")
        self.assert_has(findings, "WARN", "size=16")

    def test_office_assets_resolve_relative_modules(self):
        files = good_project_files()
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "meta.office_assets")
        self.assertEqual(self.statuses(findings), {"PASS"}, [f.message for f in findings if f.status != "PASS"])
        del files["app/js/core/latex.js"]
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "meta.office_assets")
        self.assert_has(findings, "FAIL", "app/js/core/latex.js")

    def test_dist_archives_match_sources(self):
        files = good_project_files()
        word = {rel[len("office/word-addin/"):]: content for rel, content in files.items() if rel.startswith("office/word-addin/")}
        word.update({"shared/" + rel[len("office/shared/"):]: content for rel, content in files.items() if rel.startswith("office/shared/")})
        powerpoint = {rel[len("office/powerpoint-addin/"):]: content for rel, content in files.items() if rel.startswith("office/powerpoint-addin/")}
        powerpoint.update({"shared/" + rel[len("office/shared/"):]: content for rel, content in files.items() if rel.startswith("office/shared/")})
        office_all = {rel: content for rel, content in files.items() if rel.startswith("office/")}
        libreoffice = {rel[len("integrations/libreoffice/"):]: content for rel, content in files.items() if rel.startswith("integrations/libreoffice/")}
        files["dist/formularly-word-addin.zip"] = zip_bytes(word)
        files["dist/formularly-powerpoint-addin.zip"] = zip_bytes(powerpoint)
        files["dist/formularly-office-addins.zip"] = zip_bytes(office_all)
        files["dist/formularly-libreoffice.oxt"] = zip_bytes(libreoffice)
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "meta.dist_packages")
        self.assert_has(findings, "WARN", "flat side-load layout")
        files["office/word-addin/manifest.xml"] = manifest_xml("word-addin", version="0.4.1.0") + " "
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "meta.dist_packages")
        self.assert_has(findings, "FAIL", "differs from")

    def test_office_addin_archive_layout_without_escape(self):
        files = good_project_files()
        ctx, _root = self.make_tree(files)
        entries = {}
        for rel, content in files.items():
            if rel.startswith("office/"):
                entries[rel] = content
        with zipfile.ZipFile(_root / "office-addins.zip", "w") as zf:
            for rel, content in entries.items():
                zf.writestr(rel, content.encode("utf-8") if isinstance(content, str) else content)
        with zipfile.ZipFile(_root / "office-addins.zip") as zf:
            problems = pa._reference_problems(zf.namelist(), lambda name: zf.read(name).decode("utf-8", "replace"), restrict_prefix="office/")
        self.assertTrue(any(reason.startswith("missing app/") for _rel, _ref, reason in problems))
        self.assertFalse(any(reason == "escapes root" for _rel, _ref, reason in problems))

    def test_integrations_and_examples(self):
        files = good_project_files()
        ctx, _root = self.make_tree(files)
        for check_id in ("meta.integrations", "meta.examples", "meta.gitignore"):
            findings = self.run_check(ctx, check_id)
            self.assertFalse([f for f in findings if f.status == "FAIL"], (check_id, [f.message for f in findings]))
        files["integrations/libreoffice/Scripts/python/equation_editor_uno.py"] = "def broken(:\n"
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "meta.integrations")
        self.assert_has(findings, "FAIL", "syntax error")

    # -- platform script checks -------------------------------------------

    def test_powershell_rules(self):
        good = "\ufeff$ErrorActionPreference = 'Stop'\nWrite-Host 'caf\u00e9'\n"
        ctx, _root = self.make_tree({"packaging/windows/install.ps1": good})
        findings = self.run_check(ctx, "scripts.powershell")
        self.assertEqual(self.statuses(findings), {"PASS"}, [f.message for f in findings])

        bad = (
            "#Requires -RunAsAdministrator\n"
            "Set-ItemProperty -Path 'HKLM:\\Software\\Formularly' -Name X -Value 1\n"
            "python3 -m equation_editor\n"
            "Invoke-WebRequest http://example.invalid/setup.ps1\n"
        )
        ctx, _root = self.make_tree({"packaging/windows/install.ps1": bad})
        findings = self.run_check(ctx, "scripts.powershell")
        for text in ("administrator", "HKLM", "python3", "http://"):
            self.assert_has(findings, "FAIL", text)

        no_bom = "Write-Host 'caf\u00e9'\n"
        ctx, _root = self.make_tree({"packaging/windows/install.ps1": no_bom})
        self.assert_has(self.run_check(ctx, "scripts.powershell"), "FAIL", "BOM")

        unbalanced = "$ErrorActionPreference = 'Stop'\nif ($true) {\n"
        ctx, _root = self.make_tree({"packaging/windows/install.ps1": unbalanced})
        self.assert_has(self.run_check(ctx, "scripts.powershell"), "WARN", "unbalanced braces")

    def test_batch_rules(self):
        good = "@echo off\r\nsetlocal\r\nchcp 65001 >nul\r\ncd /d \"%~dp0\"\r\npy -3 -m equation_editor serve\r\n"
        ctx, _root = self.make_tree({"packaging/windows/formularly.cmd": good})
        findings = self.run_check(ctx, "scripts.batch")
        self.assertEqual(self.statuses(findings), {"PASS"}, [f.message for f in findings])

        bad = "@echo off\npython3 -m equation_editor serve\ncopy %~dp0config.txt .\n"
        ctx, _root = self.make_tree({"packaging/windows/formularly.cmd": bad})
        findings = self.run_check(ctx, "scripts.batch")
        self.assert_has(findings, "FAIL", "python3")
        self.assert_has(findings, "WARN", "LF-only")
        self.assert_has(findings, "WARN", "%~dp0")

        probe = (
            "@echo off\r\nsetlocal EnableExtensions\r\nset \"PY=\"\r\n"
            "py -3 -c \"import sys\" >nul 2>nul\r\nif not errorlevel 1 set \"PY=py -3\"\r\n"
            "if not defined PY (\r\n  python3 -c \"import sys\" >nul 2>nul\r\n  if not errorlevel 1 set \"PY=python3\"\r\n)\r\n"
            "%PY% \"%~dp0scripts\\launcher.py\" %*\r\n"
        )
        ctx, _root = self.make_tree({"packaging/windows/formularly.cmd": probe})
        findings = self.run_check(ctx, "scripts.batch")
        self.assertNotIn("FAIL", self.statuses(findings), [f.message for f in findings])

    def test_shell_rules(self):
        good = "#!/usr/bin/env bash\nset -euo pipefail\ncd \"$(dirname \"$0\")/..\"\npython3 -m equation_editor serve\n"
        ctx, _root = self.make_tree({"packaging/linux/install.sh": good}, modes={"packaging/linux/install.sh": 0o755})
        findings = self.run_check(ctx, "scripts.shell")
        self.assertNotIn("FAIL", self.statuses(findings), [f.message for f in findings])
        self.assertNotIn("WARN", self.statuses(findings), [f.message for f in findings])

        crlf = good.replace("\n", "\r\n")
        ctx, _root = self.make_tree({"packaging/linux/install.sh": crlf})
        self.assert_has(self.run_check(ctx, "scripts.shell"), "FAIL", "carriage return")

        # awk POSIX character classes contain "[[" but are not bash syntax.
        awk_script = "#!/bin/sh\nset -eu\nawk '/^[[:space:]]*#/ { next }' \"$1\"\n"
        ctx, _root = self.make_tree(
            {"packaging/linux/uninstall.sh": awk_script},
            modes={"packaging/linux/uninstall.sh": 0o755},
        )
        findings = self.run_check(ctx, "scripts.shell")
        self.assertNotIn("WARN", self.statuses(findings), [f.message for f in findings])

    def test_desktop_entry_and_mime_consistency(self):
        mime = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">'
            '<mime-type type="application/x-formularly-eqe"><comment>Formularly equation</comment>'
            '<glob pattern="*.eqe"/></mime-type></mime-info>\n'
        )
        desktop = (
            "[Desktop Entry]\nType=Application\nName=Formularly\nExec=formularly %u\n"
            "Icon=formularly\nTerminal=false\nCategories=Education;Science;\n"
            "MimeType=application/x-formularly-eqe;x-scheme-handler/formularly;\n"
        )
        files = {"packaging/linux/formularly.desktop": desktop, "packaging/linux/formularly-mime.xml": mime}
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "scripts.desktop_files")
        self.assertNotIn("FAIL", self.statuses(findings), [f.message for f in findings])

        bad = desktop.replace("x-scheme-handler/formularly;", "")
        ctx, _root = self.make_tree({**files, "packaging/linux/formularly.desktop": bad})
        self.assert_has(self.run_check(ctx, "scripts.desktop_files"), "FAIL", "x-scheme-handler/formularly")

        bad = desktop.replace("Exec=formularly %u", "Exec=formularly")
        ctx, _root = self.make_tree({**files, "packaging/linux/formularly.desktop": bad})
        self.assert_has(self.run_check(ctx, "scripts.desktop_files"), "FAIL", "%u")

        bad_mime = mime.replace("*.eqe", "*.foo")
        ctx, _root = self.make_tree({**files, "packaging/linux/formularly-mime.xml": bad_mime})
        self.assert_has(self.run_check(ctx, "scripts.desktop_files"), "FAIL", "*.eqe")

    def test_macos_bundle_plist(self):
        info = {
            "CFBundleIdentifier": "org.formularly.app",
            "CFBundleName": "Formularly",
            "CFBundleExecutable": "formularly",
            "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": "0.4.1.0",
            "CFBundleVersion": "0.4.1.0",
            "CFBundleURLTypes": [{"CFBundleURLSchemes": ["formularly"]}],
            "CFBundleDocumentTypes": [{"CFBundleTypeExtensions": ["eqe"]}],
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "11.0",
            "CFBundleIconFile": "formularly.icns",
        }
        files = {
            "packaging/macos/Formularly.app/Contents/Info.plist": plistlib.dumps(info),
            "packaging/macos/Formularly.app/Contents/MacOS/formularly": "#!/bin/sh\n",
            "packaging/macos/Formularly.app/Contents/Resources/formularly.icns": b"icns",
        }
        ctx, _root = self.make_tree(files, modes={"packaging/macos/Formularly.app/Contents/MacOS/formularly": 0o755})
        findings = self.run_check(ctx, "scripts.macos_bundle")
        self.assertNotIn("FAIL", self.statuses(findings), [f.message for f in findings])
        self.assertNotIn("WARN", self.statuses(findings), [f.message for f in findings])

        bad_info = dict(info)
        bad_info["CFBundleURLTypes"] = []
        bad_info["CFBundleDocumentTypes"] = []
        ctx, _root = self.make_tree({**files, "packaging/macos/Formularly.app/Contents/Info.plist": plistlib.dumps(bad_info)})
        findings = self.run_check(ctx, "scripts.macos_bundle")
        self.assert_has(findings, "FAIL", "formularly URL scheme")
        self.assert_has(findings, "FAIL", ".eqe")

    def test_pyinstaller_spec(self):
        spec = (
            "a = Analysis(['packaging/frozen/entry.py'], datas=[('app/index.html', 'app')], hiddenimports=[])\n"
            "pyz = PYZ(a.pure)\n"
            "exe = EXE(pyz, a.scripts, name='Formularly')\n"
        )
        files = {
            "packaging/frozen/formularly.spec": spec,
            "packaging/frozen/entry.py": "print('hi')\n",
            "app/index.html": "<html></html>\n",
        }
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "scripts.pyinstaller")
        self.assertNotIn("FAIL", self.statuses(findings), [f.message for f in findings])
        files["packaging/frozen/formularly.spec"] = spec.replace("packaging/frozen/entry.py", "packaging/frozen/missing.py").replace("app/index.html", "app/missing.html")
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "scripts.pyinstaller")
        self.assert_has(findings, "FAIL", "missing.py")
        self.assert_has(findings, "FAIL", "missing.html")

    def test_javascript_syntax_check(self):
        ctx, _root = self.make_tree({"desktop/main.js": "function broken( {\n"})
        findings = self.run_check(ctx, "scripts.javascript")
        if pa._find_tool("node"):
            self.assert_has(findings, "FAIL", "node --check")
        else:
            self.assertEqual(self.statuses(findings), {"SKIP"})

    def test_workflow_checks(self):
        workflow = (
            "name: ci\non: [push]\n"
            "jobs:\n  test:\n    strategy:\n      matrix:\n"
            "        os: [windows-latest, macos-latest, ubuntu-latest]\n"
            "    runs-on: ${{ matrix.os }}\n    steps:\n"
            "      - uses: actions/checkout@v4\n"
            "      - uses: actions/setup-python@v5\n"
            "        with:\n          python-version: '3.12'\n"
            "      - run: python scripts/check.py\n"
        )
        files = {".github/workflows/ci.yml": workflow, "scripts/check.py": "print('ok')\n"}
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "scripts.workflows")
        self.assertEqual(self.statuses(findings), {"PASS"}, [f.message for f in findings])

        ctx, _root = self.make_tree({".github/workflows/ci.yml": workflow})
        self.assert_has(self.run_check(ctx, "scripts.workflows"), "FAIL", "scripts/check.py")

        bad = workflow.replace("      - run:", "\t- run:")
        ctx, _root = self.make_tree({**files, ".github/workflows/ci.yml": bad})
        self.assert_has(self.run_check(ctx, "scripts.workflows"), "FAIL", "tab")

    # -- runtime checks ---------------------------------------------------

    def test_runtime_server_layout_and_port_consistency(self):
        files = good_project_files()
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "runtime.server_layout")
        self.assertFalse([f for f in findings if f.status == "FAIL"], [f.message for f in findings])
        pkg = json.loads(files["package.json"])
        pkg["scripts"]["serve:https"] = "python -m equation_editor serve --https --port 9443"
        files["package.json"] = json.dumps(pkg)
        ctx, _root = self.make_tree(files)
        self.assert_has(self.run_check(ctx, "runtime.server_layout"), "FAIL", "HTTPS port mismatch")

    def test_runtime_cert_handling(self):
        files = good_project_files()
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "runtime.cert_handling")
        self.assertEqual(self.statuses(findings), {"PASS"}, [f.message for f in findings])
        files["equation_editor/server.py"] = (
            "ROOT = Path(__file__).resolve().parent.parent\n"
            "def _ensure_cert():\n"
            "    cert_dir = ROOT / 'certificates'\n"
            "    subprocess.run(['openssl', 'req'], check=True)\n"
        )
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "runtime.cert_handling")
        self.assert_has(findings, "FAIL", "openssl")
        self.assert_has(findings, "FAIL", "per-user writable")

    def test_python_portability(self):
        files = {
            "scripts/install.py": "data = open('config.json').read()\n",
            "scripts/build_notes.py": "text = open('notes.txt').read()\n",
            "scripts/launch_app.py": "import subprocess\nsubprocess.run(['python3', '-m', 'equation_editor'])\n",
            "scripts/clean.py": "from pathlib import Path\nPath('x.txt').read_text(encoding='utf-8')\n",
            "scripts/report.py": "def show(ctx):\n    return ctx.view.read_text('x.txt')\n",
            "scripts/broken.py": "def broken(:\n",
        }
        ctx, _root = self.make_tree(files)
        findings = self.run_check(ctx, "runtime.python_portability")
        install_fail = [f for f in findings if f.path == "scripts/install.py" and f.status == "FAIL"]
        self.assertTrue(install_fail, [(f.status, f.message) for f in findings])
        notes_warn = [f for f in findings if f.path == "scripts/build_notes.py" and f.status == "WARN"]
        self.assertTrue(notes_warn)
        self.assert_has(findings, "FAIL", "literal 'python3'")
        self.assert_has(findings, "FAIL", "syntax error")
        self.assertTrue(any(f.path == "scripts/clean.py" and f.status == "PASS" for f in findings))

    # -- release archive checks -------------------------------------------

    def delivery_entries(self, extra: dict[str, str | bytes] | None = None) -> dict[str, str | bytes]:
        files = good_project_files()
        entries: dict[str, str | bytes] = {f"Formularly/{rel}": content for rel, content in files.items()}
        entries["CHANGES-0.4.1.0.md"] = changelog_text()
        if extra:
            entries.update(extra)
        return entries

    def test_delivery_layout_and_required_files(self):
        entries = self.delivery_entries()
        snap, archive = self.make_zip(entries)
        ctx = self.context_for_zip(snap, archive)
        findings = self.run_check(ctx, "delivery.layout")
        self.assertNotIn("FAIL", self.statuses(findings), [f.message for f in findings])
        findings = self.run_check(ctx, "delivery.required_files")
        self.assertNotIn("FAIL", self.statuses(findings), [f.message for f in findings])

        entries_no_changes = dict(entries)
        del entries_no_changes["CHANGES-0.4.1.0.md"]
        snap, archive = self.make_zip(entries_no_changes)
        ctx = self.context_for_zip(snap, archive)
        self.assert_has(self.run_check(ctx, "delivery.layout"), "FAIL", "CHANGES-0.4.1.0.md")

        entries_missing = dict(entries)
        del entries_missing["Formularly/README.md"]
        snap, archive = self.make_zip(entries_missing)
        ctx = self.context_for_zip(snap, archive)
        self.assert_has(self.run_check(ctx, "delivery.required_files"), "FAIL", "README.md")

    def test_zip_directory_entries_are_implied(self):
        snap, archive = self.make_zip(self.delivery_entries())
        ctx = self.context_for_zip(snap, archive)
        self.assertTrue(ctx.view.is_dir("equation_editor"))
        self.assertTrue(ctx.view.is_dir("app"))
        findings = self.run_check(ctx, "runtime.server_layout")
        self.assertFalse([f for f in findings if "directory is missing" in f.message], [f.message for f in findings])
        findings = self.run_check(ctx, "meta.pyproject")
        self.assertFalse([f for f in findings if "matches no package directory" in f.message], [f.message for f in findings])

    def test_delivery_changelog_present_and_complete(self):
        snap, archive = self.make_zip(self.delivery_entries())
        ctx = self.context_for_zip(snap, archive)
        findings = self.run_check(ctx, "delivery.changelog")
        self.assertNotIn("FAIL", self.statuses(findings), [f.message for f in findings])
        entries = self.delivery_entries()
        entries["CHANGES-0.4.1.0.md"] = "# Formularly 0.4.1.0\n\nFixed.\n"
        snap, archive = self.make_zip(entries)
        ctx = self.context_for_zip(snap, archive)
        findings = self.run_check(ctx, "delivery.changelog")
        self.assert_has(findings, "FAIL", "nearly empty")

    def test_delivery_forbidden_paths(self):
        entries = self.delivery_entries({
            "Formularly/__pycache__/app.cpython-312.pyc": b"\x00",
            "Formularly/node_modules/pkg/index.js": "x",
            "Formularly/.local-tool/localhost-cert.pem": "cert",
            "Formularly/dist/desktop/Formularly.AppImage": b"bin",
            "Formularly/.DS_Store": b"x",
        })
        snap, archive = self.make_zip(entries)
        ctx = self.context_for_zip(snap, archive)
        findings = self.run_check(ctx, "delivery.forbidden")
        self.assert_has(findings, "FAIL", "cache")
        self.assert_has(findings, "FAIL", "desktop build output")
        self.assert_has(findings, "FAIL", "OS metadata")

    def test_delivery_zip_integrity(self):
        snap, archive = self.make_zip(self.delivery_entries())
        ctx = self.context_for_zip(snap, archive)
        findings = self.run_check(ctx, "delivery.zip_integrity")
        self.assertEqual(self.statuses(findings), {"PASS"}, [f.message for f in findings])

        snap, archive = self.make_zip(self.delivery_entries(), duplicate=["Formularly/README.md"])
        ctx = self.context_for_zip(snap, archive)
        self.assert_has(self.run_check(ctx, "delivery.zip_integrity"), "FAIL", "duplicate entries")

        entries = self.delivery_entries({"../evil.txt": "x", "/absolute.txt": "x", "Formularly/readme.md": "x"})
        snap, archive = self.make_zip(entries)
        ctx = self.context_for_zip(snap, archive)
        findings = self.run_check(ctx, "delivery.zip_integrity")
        self.assert_has(findings, "FAIL", "traversal")
        self.assert_has(findings, "FAIL", "absolute")
        self.assert_has(findings, "FAIL", "case-insensitive name collision")

    def test_delivery_permissions_and_encoding(self):
        entries = self.delivery_entries({"Formularly/install.sh": "#!/usr/bin/env bash\nset -euo pipefail\n"})
        snap, archive = self.make_zip(entries, modes={"Formularly/install.sh": 0o644})
        ctx = self.context_for_zip(snap, archive)
        self.assert_has(self.run_check(ctx, "delivery.permissions"), "FAIL", "not executable")
        snap, archive = self.make_zip(entries, modes={"Formularly/install.sh": 0o755})
        ctx = self.context_for_zip(snap, archive)
        findings = self.run_check(ctx, "delivery.permissions")
        self.assertEqual(self.statuses(findings), {"PASS"}, [f.message for f in findings])
        snap, archive = self.make_zip(entries, modes={"Formularly/install.sh": 0})
        ctx = self.context_for_zip(snap, archive)
        self.assert_has(self.run_check(ctx, "delivery.permissions"), "WARN", "no Unix mode bits")

        entries = self.delivery_entries({"Formularly/notes.md": b"bad \xff utf8"})
        snap, archive = self.make_zip(entries)
        ctx = self.context_for_zip(snap, archive)
        self.assert_has(self.run_check(ctx, "delivery.encoding"), "FAIL", "not valid UTF-8")

    def test_delivery_size_and_path_leaks(self):
        files = good_project_files()
        ctx, root = self.make_tree(files, artifacts=[], max_artifact_mb=50)
        artifact = root / "Formularly-0.4.1.0-linux-x86_64.AppImage"
        artifact.write_bytes(b"x" * 2048)
        ctx, _root = self.make_tree(files, artifacts=[str(artifact)], max_artifact_mb=0.001)
        self.assert_has(self.run_check(ctx, "delivery.size"), "FAIL", "above the")
        ctx, _root = self.make_tree(files, artifacts=[str(artifact)], max_artifact_mb=50)
        findings = self.run_check(ctx, "delivery.size")
        self.assertTrue(any(f.status == "PASS" and "artifact is" in f.message for f in findings))
        ctx, _root = self.make_tree(files, artifacts=[str(root / "missing.AppImage")])
        self.assert_has(self.run_check(ctx, "artifacts.format"), "FAIL", "artifact not found")

        entries = self.delivery_entries({"Formularly/notes.md": "lives in /home/alice/project and /workspace/demo\n"})
        snap, archive = self.make_zip(entries)
        ctx = self.context_for_zip(snap, archive)
        findings = self.run_check(ctx, "delivery.path_leaks")
        self.assert_has(findings, "WARN", "/home/alice/")
        self.assert_has(findings, "WARN", "/workspace/demo")
        entries = self.delivery_entries({"Formularly/notes.md": "example path /Users/you/project\n"})
        snap, archive = self.make_zip(entries)
        ctx = self.context_for_zip(snap, archive)
        self.assertEqual(self.run_check(ctx, "delivery.path_leaks")[0].status, "PASS")

    def test_artifact_formats(self):
        ctx, root = self.make_tree({"README.md": "x"})
        zip_path = root / "Formularly-0.4.1.0-linux.zip"
        zip_path.write_bytes(zip_bytes({"Formularly/README.md": "x"}))
        deb_path = root / "formularly_0.4.1.0_all.deb"
        deb_path.write_bytes(make_deb("0.4.1.0"))
        appimage = root / "Formularly-0.4.1.0-x86_64.AppImage"
        appimage.write_bytes(b"\x7fELF\x02\x01\x01\x00AI\x02" + b"\x00" * 64)
        appimage.chmod(0o755)
        wheel = root / "formularly-0.4.1.0-py3-none-any.whl"
        wheel.write_bytes(zip_bytes({"formularly-0.4.1.0.dist-info/METADATA": "Metadata-Version: 2.1\nName: formularly\nVersion: 0.4.1.0\n"}))
        ctx, _root = self.make_tree({"README.md": "x"}, artifacts=[str(zip_path), str(deb_path), str(appimage), str(wheel)])
        findings = self.run_check(ctx, "artifacts.format")
        self.assertEqual([f.message for f in findings if f.status != "PASS"], [])
        self.assertTrue(any("deb formularly 0.4.1.0" in f.message for f in findings))

        bad_deb = root / "formularly_0.4.1.0_bad.deb"
        bad_deb.write_bytes(make_deb("0.2.0.0"))
        bad_name = root / "Formularly-0.2.0.0-linux.zip"
        bad_name.write_bytes(zip_bytes({"Formularly/README.md": "x"}))
        ctx, _root = self.make_tree({"README.md": "x"}, artifacts=[str(bad_deb), str(bad_name)])
        findings = self.run_check(ctx, "artifacts.format")
        self.assert_has(findings, "FAIL", "deb control Version is '0.2.0.0'")
        self.assert_has(findings, "FAIL", "filename carries version 0.2.0.0")

        mac_zip = root / "Formularly-0.4.1.0-mac-arm64.zip"
        info = {
            "CFBundleIdentifier": "org.formularly.app",
            "CFBundleShortVersionString": "0.4.1.0",
            "CFBundleURLTypes": [{"CFBundleURLSchemes": ["formularly"]}],
            "CFBundleDocumentTypes": [{"CFBundleTypeExtensions": ["eqe"]}],
        }
        mac_zip.write_bytes(zip_bytes({"Formularly.app/Contents/Info.plist": plistlib.dumps(info)}))
        frozen = root / "formularly"
        frozen.write_bytes(b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 32)
        frozen.chmod(0o755)
        ctx, _root = self.make_tree({"README.md": "x"}, artifacts=[str(mac_zip), str(frozen)])
        findings = self.run_check(ctx, "artifacts.format")
        self.assertTrue(any("formularly://" in f.message and f.status == "PASS" for f in findings))
        self.assertTrue(any("ELF executable" in f.message and f.status == "PASS" for f in findings))
        bad_info = dict(info)
        bad_info["CFBundleShortVersionString"] = "0.2.0.0"
        mac_zip.write_bytes(zip_bytes({"Formularly.app/Contents/Info.plist": plistlib.dumps(bad_info)}))
        ctx, _root = self.make_tree({"README.md": "x"}, artifacts=[str(mac_zip)])
        self.assert_has(self.run_check(ctx, "artifacts.format"), "FAIL", "CFBundleShortVersionString")

        ctx, _root = self.make_tree({"README.md": "x"}, artifacts=["does-not-exist.AppImage"])
        self.assert_has(self.run_check(ctx, "artifacts.format"), "FAIL", "artifact not found")
        ctx, _root = self.make_tree({"README.md": "x"})
        self.assertEqual(self.statuses(self.run_check(ctx, "artifacts.format")), {"SKIP"})

    # -- overall behaviour and command line -------------------------------

    def test_all_checks_complete_without_crashing_on_good_tree(self):
        ctx, _root = self.make_tree(good_project_files())
        findings = pa.run_checks(ctx)
        crashed = [f for f in findings if "check raised" in f.message]
        self.assertFalse(crashed, crashed)
        self.assertTrue(any(f.check == "delivery.layout" and f.status == "SKIP" for f in findings))

    def test_cli_json_exit_codes_and_strict(self):
        files = good_project_files()
        ctx, root = self.make_tree(files)
        command = [sys.executable, str(MODULE_PATH), "--root", str(root), "--format", "json", "--only", "version.authoritative"]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["summary"]["failed"], 0)
        self.assertEqual(payload["summary"]["result"], "pass")
        self.assertEqual(payload["layout"], "repo")
        self.assertGreater(payload["summary"]["passed"], 10)

        files = good_project_files()
        files["package.json"] = files["package.json"].replace("0.4.1.0", "0.2.0.0")
        ctx, root = self.make_tree(files)
        bad_command = [sys.executable, str(MODULE_PATH), "--root", str(root), "--format", "json", "--only", "version.authoritative"]
        result = subprocess.run(bad_command, capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertGreaterEqual(payload["summary"]["failed"], 1)

        result = subprocess.run([sys.executable, str(MODULE_PATH), "--list-checks"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(result.returncode, 0)
        self.assertIn("version.authoritative", result.stdout)
        self.assertIn("delivery.zip_integrity", result.stdout)

        missing = subprocess.run([sys.executable, str(MODULE_PATH), "--root", str(root / "does-not-exist")], capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(missing.returncode, 2)

        files = good_project_files()
        files[".gitignore"] = "node_modules/\n"
        ctx, root = self.make_tree(files)
        base = [sys.executable, str(MODULE_PATH), "--root", str(root), "--only", "meta.gitignore"]
        relaxed = subprocess.run(base, capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(relaxed.returncode, 0, relaxed.stdout + relaxed.stderr)
        strict = subprocess.run(base + ["--strict"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(strict.returncode, 1, strict.stdout + strict.stderr)

    def test_markdown_and_text_reports(self):
        ctx, _root = self.make_tree(good_project_files())
        findings = pa.run_checks(ctx)
        text = pa.format_text(findings, ctx)
        self.assertIn("Formularly packaging audit", text)
        self.assertIn("Result:", text)
        markdown = pa.format_markdown(findings, ctx)
        self.assertIn("| Status | Check | Detail | Path |", markdown)
        verbose = pa.format_text(findings, ctx, verbose=True)
        self.assertIn("PASS", verbose)


def changelog_text() -> str:
    lines = ["# Formularly 0.4.1.0", "", "Windows, macOS, Linux, Word, PowerPoint and the web are covered.", ""]
    sections = ["Installer", "Command line", "Editor", "Word and PowerPoint", "Chemistry", "Tests"]
    lines.extend(f"**{name}** — Behaviour is covered by its checks and described in the documentation." for name in sections)
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    unittest.main(verbosity=2)
