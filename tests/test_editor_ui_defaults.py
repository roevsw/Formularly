"""Editor UI defaults: symbol palette order, theme label and Maxwell library entry."""

from __future__ import annotations

import importlib.util
import json
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


class _ButtonParser(HTMLParser):
    """Collect the attributes, inner text and SVG presence of #btn-theme."""

    def __init__(self) -> None:
        super().__init__()
        self.button: dict | None = None
        self._current: dict | None = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "button" and attributes.get("id") == "btn-theme":
            self._current = {"attrs": attributes, "text": [], "svg": False}
        elif self._current is not None and tag == "svg":
            self._current["svg"] = True

    def handle_endtag(self, tag):
        if tag == "button" and self._current is not None:
            self.button = self._current
            self._current = None

    def handle_data(self, data):
        if self._current is not None:
            self._current["text"].append(data)


def _load_build_data():
    path = ROOT / "scripts" / "build_data.py"
    module_spec = importlib.util.spec_from_file_location("formularly_build_data", path)
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    return module


class ThemeButtonTests(unittest.TestCase):
    def test_theme_button_has_visible_text_label(self):
        parser = _ButtonParser()
        parser.feed(_read("app/index.html"))
        self.assertIsNotNone(parser.button, "theme button not found")
        button = parser.button
        label = "".join(button["text"]).strip()
        self.assertEqual(label, "Theme")
        self.assertTrue(button["svg"], "theme button should keep its icon")
        self.assertIn("theme-btn", button["attrs"].get("class", "").split())
        self.assertIn("theme", button["attrs"].get("aria-label", "").lower())
        self.assertIn("theme", button["attrs"].get("title", "").lower())

    def test_theme_button_label_is_styled_for_its_text(self):
        css = _read("app/styles/main.css")
        self.assertRegex(css, r"\.icon-btn\.theme-btn\s*\{[^}]*width:\s*auto")
        self.assertRegex(css, r"\.theme-btn\s+\.theme-label\s*\{[^}]*font-size:")

    def test_theme_button_accessibility_text_tracks_theme(self):
        app = _read("app/js/app.js")
        self.assertIn("function updateThemeIcon()", app)
        block = app.split("function updateThemeIcon()", 1)[1].split("\n}", 1)[0]
        self.assertIn("Switch to light theme", block)
        self.assertIn("Switch to dark theme", block)
        self.assertIn("setAttribute('aria-label', label)", block)


class SymbolPaletteWiringTests(unittest.TestCase):
    def test_palette_uses_common_ordering_module(self):
        app = _read("app/js/app.js")
        self.assertIn("from './core/symbol-palette.js'", app)
        self.assertIn("orderSymbols(list)", app)
        module = _read("app/js/core/symbol-palette.js")
        self.assertIn("export const COMMON_MATH_SYMBOLS", module)
        self.assertIn("export function orderSymbols", module)
        self.assertIn("export function isDemotedSymbol", module)

    def test_service_worker_caches_the_palette_module(self):
        self.assertIn("'./js/core/symbol-palette.js'", _read("app/sw.js"))

    def test_symbol_table_still_contains_every_symbol(self):
        data = json.loads(_read("app/data/symbols.json"))
        self.assertEqual(data["count"], len(data["symbols"]))
        self.assertGreaterEqual(data["count"], 3000)
        chars = {entry["char"] for entry in data["symbols"]}
        for ch in ["π", "∞", "±", "∑", "∫", "α", "Ω", "#", "$", "%", "&", "_", "{", "|", "}", "Ͱ", "ͱ", "Ͳ"]:
            self.assertIn(ch, chars)


class MaxwellLibraryTests(unittest.TestCase):
    TITLE = "Maxwell's equations (differential)"

    def _entry(self):
        data = json.loads(_read("app/data/equations.json"))
        self.assertEqual(data["count"], len(data["equations"]))
        entries = [entry for entry in data["equations"] if entry["title"] == self.TITLE]
        self.assertEqual(len(entries), 1)
        return data, entries[0]

    def test_maxwell_entry_contains_all_four_laws(self):
        _, entry = self._entry()
        latex = entry["latex"]
        self.assertEqual(entry["category"], "Physics")
        self.assertTrue(latex.startswith(r"\begin{aligned}"))
        self.assertTrue(latex.endswith(r"\end{aligned}"))
        self.assertEqual(latex.count("{"), latex.count("}"))
        self.assertEqual(latex.count(r"\nabla"), 4)
        self.assertIn(r"\nabla\cdot\mathbf{E}", latex)
        self.assertIn(r"\frac{\rho}{\varepsilon_0}", latex)
        self.assertIn(r"\nabla\cdot\mathbf{B}", latex)
        self.assertIn(r"\nabla\times\mathbf{E}", latex)
        self.assertIn(r"-\frac{\partial\mathbf{B}}{\partial t}", latex)
        self.assertIn(r"\nabla\times\mathbf{B}", latex)
        self.assertIn(r"\mu_0\mathbf{J}", latex)
        self.assertIn(r"\mu_0\varepsilon_0\frac{\partial\mathbf{E}}{\partial t}", latex)
        self.assertIn(r"\\", latex)

    def test_generator_matches_library_entry(self):
        _, entry = self._entry()
        build_data = _load_build_data()
        generated = build_data.build_equations()
        matches = [item for item in generated["equations"] if item["title"] == self.TITLE]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["latex"], entry["latex"])
        self.assertEqual(matches[0]["category"], entry["category"])

    def test_faraday_and_ampere_entries_remain(self):
        data, _ = self._entry()
        titles = {item["title"] for item in data["equations"]}
        self.assertIn("Faraday's law", titles)
        self.assertIn("Ampère-Maxwell law", titles)


if __name__ == "__main__":
    unittest.main()
