"""Version consistency checks for the 0.3.0.0 release.

Every place the product version is published -- package manifests, Python
module constants, the JavaScript engine exports, the Office manifests, the
LibreOffice extension description, the service-worker cache name, the
application footer, the documentation example and the tests that pin the
release -- must agree with the canonical version in
``equation_editor/__init__.py``.

Data-file format versions (the ``.eqe``/AST schema, element-data version,
persisted-state versions and MCP protocol versions) are separate; they are
pinned here so that a product version change never moves them.
"""

from __future__ import annotations

import json
import os
import re
import sys
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor import __version__ as CANONICAL  # noqa: E402

# Release version this tree is prepared for; bump together with the
# version occurrences listed in scripts/ci/check_version.mjs.
EXPECTED_RELEASE = "0.4.1.0"

# Previous release strings that must no longer appear in code, manifests,
# tests or web assets (documentation may mention them historically).
PREVIOUS_RELEASES = ("0.1.0.0", "0.2.0.0")

FOUR_PART_RE = re.compile(r"(?<![0-9.])\d+\.\d+\.\d+\.\d+(?![0-9.])")
IPV4_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+\.\d+$")

SKIP_DIRS = {"node_modules", "__pycache__", "dist"}
# These files name previous releases on purpose (the stale-version list).
SELF_PATHS = {"tests/test_version_consistency.py",
              "scripts/audit_packaging.py", "tests/test_release_packaging_audit.py",
              "scripts/ci/check_version.mjs", "scripts/check_docs.mjs"}
DOC_PREFIXES = ("docs/",)
DOC_FILES = ("README.md", "THIRD_PARTY_NOTICES.md")
TEXT_SUFFIXES = {
    ".py", ".js", ".mjs", ".cjs", ".json", ".toml", ".xml", ".html", ".htm", ".css",
    ".md", ".txt", ".sh", ".cs", ".csproj", ".xcu", ".yml", ".yaml", ".cfg", ".ini",
    ".eqp",
}
TEXT_NAMES = {"Makefile", "LICENSE", "README", "VERSION"}


def read(rel: str) -> str:
    """Read a UTF-8 text file from the repository without newline translation."""
    return (ROOT / rel).read_bytes().decode("utf-8")


def single(rel: str, pattern: str) -> str:
    """Return the single version capture from ``pattern`` in ``rel``."""
    matches = list(re.finditer(pattern, read(rel)))
    if len(matches) != 1:
        raise AssertionError(f"{rel}: expected one version occurrence for {pattern!r}, found {len(matches)}")
    return matches[0].group("v")


def load_json(rel: str):
    return json.loads(read(rel))


class ManifestVersionTests(unittest.TestCase):
    def test_canonical_version_is_the_release(self):
        self.assertEqual(CANONICAL, EXPECTED_RELEASE)
        self.assertRegex(CANONICAL, VERSION_RE)

    def test_package_manifests_match(self):
        self.assertEqual(load_json("package.json")["version"], CANONICAL)
        self.assertEqual(load_json("desktop/package.json")["version"], CANONICAL)


    def test_readme_banner_when_present_matches(self):
        match = re.search(r"\*\*Version (?P<v>\d+\.\d+\.\d+\.\d+)\*\*", read("README.md"))
        if match:
            self.assertEqual(match.group("v"), CANONICAL, "README.md still advertises an earlier release")


class PythonVersionTests(unittest.TestCase):
    def test_runtime_module_versions(self):
        from equation_editor import (
            calc_engine,
            eqbridge,
            handwriting_pipeline,
            kinetics,
            latexcodec,
            mcp_server,
            oxidation,
            reaction_predict,
        )
        from equation_editor.eqgraph import __version__ as eqgraph_version
        from equation_editor.eqgraph import mcp as eqgraph_mcp
        from equation_editor.handwriting_pipeline import providers
        from equation_editor.latexcodec import mcp_handlers

        self.assertEqual(calc_engine.VERSION, CANONICAL)
        self.assertEqual(kinetics.KINETICS_VERSION, CANONICAL)
        self.assertEqual(reaction_predict.__version__, CANONICAL)
        self.assertEqual(oxidation.__version__, CANONICAL)
        self.assertEqual(eqbridge.__version__, CANONICAL)
        self.assertEqual(eqgraph_mcp.SERVER_VERSION, CANONICAL)
        self.assertEqual(eqgraph_version, CANONICAL)
        self.assertEqual(handwriting_pipeline.__version__, CANONICAL)
        self.assertEqual(providers.PROVIDER_VERSION, CANONICAL)
        self.assertEqual(latexcodec.__version__, CANONICAL)
        self.assertEqual(mcp_handlers.SERVER_VERSION, CANONICAL)
        self.assertEqual(mcp_server.SERVER_VERSION, CANONICAL)

    def test_latexcodec_cli_version_string(self):
        self.assertEqual(
            single("equation_editor/latexcodec/cli.py", r'version="latexcodec (?P<v>[^"]+)"'),
            CANONICAL,
        )


class JavaScriptAndWebVersionTests(unittest.TestCase):
    def test_javascript_engine_exports(self):
        sites = (
            ("app/js/core/calc-engine.js", r"export const VERSION = '(?P<v>[^']+)';"),
            ("app/js/core/kinetics.js", r"export const KINETICS_VERSION = '(?P<v>[^']+)';"),
            ("app/js/core/reaction.js", r"export const REACTION_ENGINE_VERSION = '(?P<v>[^']+)';"),
            ("app/js/core/reaction-predict.js", r"export const VERSION = '(?P<v>[^']+)';"),
            ("app/js/ui/calculator-keypad.js", r"export const KEYPAD_VERSION = '(?P<v>[^']+)';"),
        )
        for rel, pattern in sites:
            with self.subTest(file=rel):
                self.assertEqual(single(rel, pattern), CANONICAL)

    def test_service_worker_cache_name(self):
        self.assertEqual(single("app/sw.js", r"const CACHE = 'formularly-v(?P<v>[^']+)';"), CANONICAL)

    def test_application_footer(self):
        self.assertEqual(
            single("app/index.html", r"<span>v(?P<v>[0-9.]+)\s*·\s*MIT License</span>"),
            CANONICAL,
        )

    def test_bundled_plugin_manifest(self):
        self.assertEqual(
            single("app/plugins/physics-pack.js", r"manifest:\s*\{[^}\n]*\bversion:\s*'(?P<v>[^']+)'"),
            CANONICAL,
        )

    def test_documentation_plugin_example(self):
        self.assertEqual(
            single("docs/PLUGINS.md", r"version:\s*'(?P<v>\d+\.\d+\.\d+\.\d+)'"),
            CANONICAL,
        )


class OfficeManifestVersionTests(unittest.TestCase):
    def _xml_version(self, rel: str) -> str:
        root = ET.fromstring(read(rel))
        for element in root.iter():
            if element.tag.rsplit("}", 1)[-1] == "Version":
                return (element.text or "").strip()
        self.fail(f"{rel}: no <Version> element")

    def test_word_addin_manifest_version(self):
        self.assertEqual(self._xml_version("office/word-addin/manifest.xml"), CANONICAL)

    def test_powerpoint_addin_manifest_version(self):
        self.assertEqual(self._xml_version("office/powerpoint-addin/manifest.xml"), CANONICAL)

    def test_libreoffice_description_version(self):
        root = ET.fromstring(read("integrations/libreoffice/description.xml"))
        versions = [
            element.attrib.get("value")
            for element in root.iter()
            if element.tag.rsplit("}", 1)[-1] == "version"
        ]
        self.assertEqual(versions, [CANONICAL])

    def test_dist_archives_match_when_present(self):
        dist = ROOT / "dist"
        if not dist.is_dir():
            self.skipTest("dist/ is not built in this tree")
        archives = sorted(list(dist.glob("*.zip")) + list(dist.glob("*.oxt")))
        self.assertTrue(archives, "dist/ contains no add-in archives")
        for archive in archives:
            with self.subTest(archive=archive.name):
                with zipfile.ZipFile(archive) as zf:
                    versions = []
                    for entry in zf.namelist():
                        if entry.endswith("manifest.xml") and "META-INF" not in entry:
                            xml = zf.read(entry).decode("utf-8")
                            versions.extend(re.findall(r"<Version>([^<]+)</Version>", xml))
                        if entry.endswith("description.xml"):
                            xml = zf.read(entry).decode("utf-8")
                            versions.extend(re.findall(r'<version value="([^"]+)"/>', xml))
                self.assertTrue(versions, f"{archive.name} carries no manifest version")
                for value in versions:
                    self.assertEqual(value, CANONICAL, f"{archive.name} must be rebuilt for {CANONICAL}")


class VersionPinAssertionTests(unittest.TestCase):
    """The existing tests that pin a module version must use the release."""

    def test_python_test_assertions(self):
        self.assertEqual(
            single("tests/test_calc_engine.py", r'self\.assertEqual\(ce\.VERSION,\s*"(?P<v>[^"]+)"\)'),
            CANONICAL,
        )
        self.assertEqual(
            single("tests/test_kinetics.py", r'self\.assertEqual\(K\.KINETICS_VERSION,\s*"(?P<v>[^"]+)"\)'),
            CANONICAL,
        )

    def test_javascript_test_assertions(self):
        self.assertEqual(
            single("tests/js/calc-engine.test.mjs", r"assert\.equal\(VERSION,\s*'(?P<v>[^']+)'\);"),
            CANONICAL,
        )
        self.assertEqual(
            single("tests/js/kinetics.test.mjs", r"assert\.equal\(K\.KINETICS_VERSION,\s*'(?P<v>[^']+)'\);"),
            CANONICAL,
        )


class FormatVersionTests(unittest.TestCase):
    """Data-file format versions are independent of the product release."""

    def test_json_format_versions(self):
        self.assertEqual(load_json("app/data/elements.json")["meta"]["version"], "1.0.0")
        self.assertEqual(load_json("app/data/elements.json")["meta"]["schema"], 1)
        self.assertEqual(load_json("app/data/equations.json")["version"], 1)
        self.assertEqual(load_json("app/data/symbols.json")["version"], 1)
        self.assertEqual(load_json("app/data/templates.json")["version"], 1)
        self.assertEqual(load_json("app/data/calculator/session-parity.json")["version"], 1)
        self.assertEqual(load_json("equation_editor/geometry_data.json")["meta"]["version"], "1.0.0")
        self.assertEqual(load_json("tests/acceptance/fixtures/manifest.json")["version"], "1.0.0")

    def test_javascript_state_and_ast_versions(self):
        self.assertIn('export const AST_VERSION = 1;', read("app/js/core/ast.js"))
        self.assertIn("export const MODE_STATE_VERSION = 1;", read("app/js/core/calculator/modes.js"))
        self.assertIn("export const SESSION_VERSION = 1;", read("app/js/core/calculator_session.js"))
        self.assertIn("export const IR_VERSION = 1;", read("app/js/core/calculator/adapters/calc-ir.js"))
        # The calculator keypad state version is a storage schema number, unlike
        # the product version exported by the UI keypad component.
        self.assertIn("export const KEYPAD_VERSION = 1;", read("app/js/core/calculator/keypad.js"))
        self.assertIn('"version":"1.0.0","schema":1', read("app/js/core/elements-data.js"))
        self.assertIn('"version": "1.0.0"', read("app/js/core/oxidation_data.js"))

    def test_python_format_and_protocol_versions(self):
        from equation_editor.handwriting_pipeline import models
        from equation_editor.latexcodec import ast_nodes, server

        self.assertEqual(ast_nodes.AST_VERSION, "1.0")
        self.assertEqual(models.PROTOCOL_VERSION, "2025-06-18")
        self.assertEqual(server.SUPPORTED_PROTOCOL_VERSIONS, ["2024-11-05", "2025-03-26", "2025-06-18"])
        self.assertIn("'version': 1", read("equation_editor/documents.py"))


class StaleVersionTests(unittest.TestCase):
    def test_no_previous_release_in_code_or_manifests(self):
        offenders = []
        unexpected = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = sorted(
                d for d in dirnames
                if not (d.startswith(".") and d != ".github") and d not in SKIP_DIRS
            )
            for name in sorted(filenames):
                path = Path(dirpath) / name
                rel = path.relative_to(ROOT).as_posix()
                if rel in SELF_PATHS:
                    continue
                if rel.startswith(DOC_PREFIXES) or rel in DOC_FILES or rel.startswith("CHANGES-") or rel.endswith(".md"):
                    continue
                if path.suffix.lower() not in TEXT_SUFFIXES and path.name not in TEXT_NAMES:
                    continue
                try:
                    text = path.read_bytes().decode("utf-8")
                except (UnicodeDecodeError, OSError):
                    continue
                if "\x00" in text:
                    continue
                for number, line in enumerate(text.splitlines(), start=1):
                    for old in PREVIOUS_RELEASES:
                        if old != CANONICAL and old in line:
                            offenders.append(f"{rel}:{number}: {old}")
                    for token in FOUR_PART_RE.findall(line):
                        if IPV4_RE.match(token) or token == CANONICAL or token in PREVIOUS_RELEASES:
                            continue
                        unexpected.append(f"{rel}:{number}: {token}")
        self.assertEqual(offenders, [], "stale product version strings remain in code or manifests")
        self.assertEqual(unexpected, [], "unexpected four-part version strings found")


if __name__ == "__main__":
    unittest.main()
