"""Checks for the periodic table data, stylesheet and component assets.

These run with the standard library only (``python -m unittest``): the
element data is validated against CIAAW 2024 abridged atomic weights and
the layout rules, and every colour pair used by the component is checked
for WCAG contrast in the light, dark, high-contrast and high-contrast dark
themes. Browser behaviour is covered by the end-to-end browser suites.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DATA_JS = ROOT / "app" / "js" / "core" / "periodic-table-records.js"
COMPONENT_JS = ROOT / "app" / "js" / "ui" / "element-picker.js"
WIRING_JS = ROOT / "app" / "js" / "ui" / "element-picker-wiring.js"
PANEL_JS = ROOT / "app" / "js" / "ui" / "element-picker-panel.js"
STYLE_CSS = ROOT / "app" / "styles" / "element-picker.css"
INDEX_HTML = ROOT / "app" / "index.html"


def parse_elements():
    source = DATA_JS.read_text(encoding="utf-8")
    block = re.search(r"export const ELEMENTS = \[(.*?)\n\];", source, re.S)
    if not block:
        raise AssertionError("ELEMENTS array not found")
    rows = []
    for line in block.group(1).splitlines():
        line = line.strip().rstrip(",")
        if line:
            rows.append(json.loads(line))
    return rows


# --- colour helpers ---------------------------------------------------------
def rgb(value):
    value = value.strip()
    if not value.startswith("#"):
        raise ValueError(f"not a hex colour: {value!r}")
    value = value[1:]
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def luminance(value):
    def channel(v):
        v /= 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    r, g, b = rgb(value)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a, b):
    la, lb = luminance(a), luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def css_block(source, selector):
    """Return the declarations of the first rule whose selector matches exactly."""
    pattern = re.compile(r"(?:^|\n)\s*" + re.escape(selector) + r"\s*\{([^}]*)\}", re.S)
    m = pattern.search(source)
    return m.group(1) if m else ""


def css_vars(block):
    out = {}
    for name, value in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", block):
        out[name] = value.strip()
    return out


def resolve_colour(value):
    """Resolve a colour token to #rrggbb, using the var() fallback."""
    if value is None:
        return None
    value = value.strip()
    m = re.match(r"var\((--[\w-]+)(?:\s*,\s*([^)]+))?\)$", value)
    if m:
        value = (m.group(2) or "").strip()
    if value.startswith("#"):
        return value
    return None


class ElementPickerDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.elements = parse_elements()
        cls.by_symbol = {e["symbol"]: e for e in cls.elements}
        cls.by_z = {e["z"]: e for e in cls.elements}

    def test_all_118_elements_present(self):
        self.assertEqual(len(self.elements), 118)
        self.assertEqual(sorted(self.by_z), list(range(1, 119)))
        self.assertEqual(len(self.by_symbol), 118)
        self.assertEqual(len({e["name"] for e in self.elements}), 118)

    def test_required_fields(self):
        required = ("z", "symbol", "name", "weight", "weightText", "category", "group", "period",
                    "block", "row", "col", "electronConfiguration", "electronegativity",
                    "oxidationStates", "state", "meltingPoint", "boilingPoint", "density", "discovered")
        for el in self.elements:
            for key in required:
                self.assertIn(key, el, f"{el['symbol']} missing {key}")
            self.assertGreater(el["weight"], 0, el["symbol"])
            self.assertIn(el["state"], ("solid", "liquid", "gas"), el["symbol"])
            self.assertIn(el["block"], ("s", "p", "d", "f"), el["symbol"])
            self.assertIn(el["category"], (
                "alkali-metal", "alkaline-earth-metal", "transition-metal", "post-transition-metal",
                "metalloid", "nonmetal", "halogen", "noble-gas", "lanthanide", "actinide"), el["symbol"])

    def test_ciaaw_2024_abridged_atomic_weights(self):
        expected = {
            "H": 1.008, "C": 12.011, "N": 14.007, "O": 15.999, "Na": 22.990, "Mg": 24.305,
            "Al": 26.982, "Si": 28.085, "P": 30.974, "S": 32.06, "Cl": 35.45, "K": 39.098,
            "Ca": 40.078, "Fe": 55.845, "Cu": 63.546, "Zn": 65.38, "Ag": 107.87, "I": 126.9,
            "Au": 196.97, "Pb": 207.2, "U": 238.03,
        }
        for symbol, weight in expected.items():
            self.assertAlmostEqual(self.by_symbol[symbol]["weight"], weight, places=4, msg=symbol)
            self.assertAlmostEqual(float(self.by_symbol[symbol]["weightText"]), weight, places=4, msg=symbol)
        # Display text keeps CIAAW's significant digits.
        self.assertEqual(self.by_symbol["H"]["weightText"], "1.0080")
        self.assertEqual(self.by_symbol["Na"]["weightText"], "22.990")
        self.assertEqual(self.by_symbol["Ca"]["weightText"], "40.078")
        self.assertEqual(self.by_symbol["O"]["weightUncertainty"], 0.001)

    def test_bracketed_mass_numbers_without_standard_weight(self):
        bracketed = [e for e in self.elements if e["massNumberOnly"]]
        self.assertEqual(len(bracketed), 34)
        for el in bracketed:
            self.assertRegex(el["weightText"], r"^\[\d+\]$", el["symbol"])
            self.assertEqual(int(el["weightText"].strip("[]")), el["weight"], el["symbol"])
            self.assertIsNone(el["weightUncertainty"], el["symbol"])
        self.assertEqual(self.by_symbol["Tc"]["weightText"], "[98]")
        self.assertEqual(self.by_symbol["Mc"]["weightText"], "[286]")
        self.assertEqual(self.by_symbol["Og"]["weightText"], "[295]")
        self.assertEqual(self.by_symbol["Fe"]["massNumberOnly"], False)

    def test_layout_is_18_columns_with_two_f_block_rows(self):
        occupied = {}
        for el in self.elements:
            key = (el["row"], el["col"])
            self.assertNotIn(key, occupied, f"collision at {key}")
            occupied[key] = el["symbol"]
            if el["row"] <= 7:
                self.assertTrue(1 <= el["col"] <= 18, el["symbol"])
                self.assertEqual(el["row"], el["period"], el["symbol"])
            else:
                self.assertTrue(3 <= el["col"] <= 17, el["symbol"])

        def at(symbol):
            el = self.by_symbol[symbol]
            return (el["row"], el["col"])

        self.assertEqual(at("H"), (1, 1))
        self.assertEqual(at("He"), (1, 18))
        self.assertEqual(at("Li"), (2, 1))
        self.assertEqual(at("B"), (2, 13))
        self.assertEqual(at("Ne"), (2, 18))
        self.assertEqual(at("Fe"), (4, 8))
        self.assertEqual(at("Kr"), (4, 18))
        self.assertEqual(at("Ba"), (6, 2))
        self.assertEqual(at("Hf"), (6, 4))
        self.assertEqual(at("Rn"), (6, 18))
        self.assertEqual(at("Ra"), (7, 2))
        self.assertEqual(at("Rf"), (7, 4))
        self.assertEqual(at("Og"), (7, 18))
        self.assertEqual(at("La"), (8, 3))
        self.assertEqual(at("Lu"), (8, 17))
        self.assertEqual(at("Ac"), (9, 3))
        self.assertEqual(at("Lr"), (9, 17))
        # 88 main-grid elements plus 2 placeholders leaves 36 gaps in the 18x7 grid.
        main_cells = sum(1 for el in self.elements if el["row"] <= 7)
        self.assertEqual(main_cells, 88)
        self.assertEqual(18 * 7 - main_cells - 2, 36)
        self.assertEqual(sum(1 for el in self.elements if el["row"] == 8), 15)
        self.assertEqual(sum(1 for el in self.elements if el["row"] == 9), 15)

    def test_groups_periods_and_blocks(self):
        cases = {
            "H": (1, 1, "s"), "He": (1, 18, "s"), "Li": (2, 1, "s"), "B": (2, 13, "p"),
            "O": (2, 16, "p"), "Fe": (4, 8, "d"), "Zn": (4, 12, "d"), "Ga": (4, 13, "p"),
            "Xe": (5, 18, "p"), "Cs": (6, 1, "s"), "Au": (6, 11, "d"), "Rn": (6, 18, "p"),
            "Fr": (7, 1, "s"), "Og": (7, 18, "p"), "U": (7, None, "f"), "La": (6, None, "f"),
            "Lu": (6, None, "f"), "Ac": (7, None, "f"), "Lr": (7, None, "f"),
        }
        for symbol, (period, group, block) in cases.items():
            el = self.by_symbol[symbol]
            self.assertEqual((el["period"], el["group"], el["block"]), (period, group, block), symbol)
        for el in self.elements:
            if el["block"] == "f":
                self.assertIsNone(el["group"])
                self.assertIn(el["category"], ("lanthanide", "actinide"))
            else:
                self.assertIsNotNone(el["group"])

    def test_electron_configurations_have_z_electrons(self):
        cores = {"He": 2, "Ne": 10, "Ar": 18, "Kr": 36, "Xe": 54, "Rn": 86}
        for el in self.elements:
            config = el["electronConfiguration"]
            m = re.match(r"^\[([A-Z][a-z]?)\]\s*(.*)$", config)
            total = 0
            rest = config
            if m:
                total += cores[m.group(1)]
                rest = m.group(2)
            for shell, count in re.findall(r"(\d)[spdf](\d+)", rest):
                total += int(count)
            self.assertEqual(total, el["z"], f"{el['symbol']}: {config}")
            # Orbitals must be sorted by principal quantum number, then s p d f.
            orbitals = re.findall(r"(\d)([spdf])(\d+)", rest)
            order = [(int(n), "spdf".index(l)) for n, l, _ in orbitals]
            self.assertEqual(order, sorted(order), f"{el['symbol']}: {config}")
        self.assertEqual(self.by_symbol["Fe"]["electronConfiguration"], "[Ar] 3d6 4s2")
        self.assertEqual(self.by_symbol["Cu"]["electronConfiguration"], "[Ar] 3d10 4s1")
        self.assertEqual(self.by_symbol["Au"]["electronConfiguration"], "[Xe] 4f14 5d10 6s1")
        self.assertTrue(self.by_symbol["Og"]["configPredicted"])
        self.assertFalse(self.by_symbol["Fe"]["configPredicted"])

    def test_chemistry_module_symbols_agree_when_present(self):
        chem = ROOT / "app" / "js" / "core" / "chemistry.js"
        if not chem.exists():
            self.skipTest("chemistry.js not present in this checkout")
        source = chem.read_text(encoding="utf-8")
        m = re.search(r"export const ELEMENT_SYMBOLS = \[(.*?)\];", source, re.S)
        self.assertIsNotNone(m)
        symbols = re.findall(r"'([A-Z][a-z]?)'", m.group(1))
        self.assertEqual(symbols, [e["symbol"] for e in self.elements])

    def test_representative_properties(self):
        o = self.by_symbol["O"]
        self.assertEqual((o["electronegativity"], o["oxidationStates"], o["state"]), (3.44, [-2, -1, 1, 2], "gas"))
        self.assertEqual((o["meltingPoint"], o["boilingPoint"], o["discovered"]), (54.36, 90.2, "1774"))
        self.assertIn(7, self.by_symbol["Mn"]["oxidationStates"])
        self.assertIsNone(self.by_symbol["He"]["electronegativity"])
        self.assertEqual(self.by_symbol["Br"]["state"], "liquid")
        self.assertEqual(self.by_symbol["Hg"]["state"], "liquid")
        self.assertTrue(self.by_symbol["Og"]["statePredicted"])
        self.assertEqual(self.by_symbol["Fe"]["name"], "Iron")


class ElementPickerStyleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.css = STYLE_CSS.read_text(encoding="utf-8")
        cls.base = css_vars(css_block(cls.css, ".ep"))
        cls.dark = {**cls.base, **css_vars(css_block(cls.css, 'html[data-theme="dark"] .ep'))}
        cls.hc = {**cls.base, **css_vars(css_block(cls.css, 'html[data-contrast="high"] .ep'))}
        cls.hc_dark = {
            **cls.hc,
            **css_vars(css_block(cls.css, 'html[data-contrast="high"][data-theme="dark"] .ep')),
        }

    def category_colours(self, theme_prefix=""):
        out = {}
        prefix = (theme_prefix + " ") if theme_prefix else ""
        for cat in ("alkali-metal", "alkaline-earth-metal", "transition-metal", "post-transition-metal",
                    "metalloid", "nonmetal", "halogen", "noble-gas", "lanthanide", "actinide"):
            selector = f'{prefix}.ep [data-category="{cat}"]'
            block = css_block(self.css, selector)
            self.assertTrue(block, f"missing colour rule for {selector}")
            values = css_vars(block)
            out[cat] = (resolve_colour(values.get("--ep-cat")), resolve_colour(values.get("--ep-cat-bg")))
        return out

    def test_theme_tokens_exist(self):
        for name in ("--ep-bg", "--ep-bg-soft", "--ep-bg-softer", "--ep-border", "--ep-text",
                     "--ep-text-2", "--ep-muted", "--ep-primary", "--ep-primary-soft", "--ep-on-primary"):
            self.assertIn(name, self.base, name)
        self.assertIn('html[data-theme="dark"] .ep', self.css)
        self.assertIn('html[data-contrast="high"] .ep', self.css)
        self.assertIn('html[data-contrast="high"][data-theme="dark"] .ep', self.css)
        self.assertIn("'STIX Two Math'", self.css)
        self.assertIn("forced-colors", self.css)
        self.assertIn("prefers-reduced-motion", self.css)
        self.assertIn('html[data-motion="reduce"]', self.css)
        self.assertIn("@container", self.css)

    def test_text_contrast_in_every_theme(self):
        themes = {"light": self.base, "dark": self.dark, "high-contrast": self.hc, "high-contrast-dark": self.hc_dark}
        for name, tokens in themes.items():
            t = {k: resolve_colour(v) for k, v in tokens.items()}
            with self.subTest(theme=name):
                self.assertGreaterEqual(contrast(t["--ep-text"], t["--ep-bg"]), 7.0)
                self.assertGreaterEqual(contrast(t["--ep-text-2"], t["--ep-bg"]), 4.5)
                self.assertGreaterEqual(contrast(t["--ep-muted"], t["--ep-bg"]), 4.5)
                self.assertGreaterEqual(contrast(t["--ep-muted"], t["--ep-bg-soft"]), 4.5)
                self.assertGreaterEqual(contrast(t["--ep-text-2"], t["--ep-bg-softer"]), 4.5)
                self.assertGreaterEqual(contrast(t["--ep-primary"], t["--ep-bg"]), 4.5)
                self.assertGreaterEqual(contrast(t["--ep-primary"], t["--ep-primary-soft"]), 4.5)
                self.assertGreaterEqual(contrast(t["--ep-on-primary"], t["--ep-primary"]), 4.5)
                self.assertGreaterEqual(contrast(t["--ep-text"], t["--ep-bg-soft"]), 7.0)

    def test_category_colours_contrast_with_text(self):
        light = self.category_colours()
        dark = self.category_colours('html[data-theme="dark"]')
        self.assertEqual(set(light), set(dark))
        for cat, (accent, bg) in light.items():
            with self.subTest(theme="light", category=cat):
                self.assertIsNotNone(accent)
                self.assertIsNotNone(bg)
                # Accent stripe/swatch is a graphical element: 3:1 against the surface.
                self.assertGreaterEqual(contrast(accent, "#ffffff"), 3.0)
                # Cell text and its small labels stay readable on the tinted cell.
                self.assertGreaterEqual(contrast(resolve_colour(self.base["--ep-text"]), bg), 7.0)
                self.assertGreaterEqual(contrast(resolve_colour(self.base["--ep-text-2"]), bg), 7.0)
        for cat, (accent, bg) in dark.items():
            with self.subTest(theme="dark", category=cat):
                self.assertIsNotNone(accent)
                self.assertIsNotNone(bg)
                self.assertGreaterEqual(contrast(accent, resolve_colour(self.dark["--ep-bg"])), 3.0)
                self.assertGreaterEqual(contrast(resolve_colour(self.dark["--ep-text"]), bg), 7.0)
                self.assertGreaterEqual(contrast(resolve_colour(self.dark["--ep-text-2"]), bg), 7.0)

    def test_high_contrast_overrides_flatten_categories(self):
        block = css_block(self.css, 'html[data-contrast="high"] .ep [data-category]')
        self.assertIn("--ep-cat: currentColor", block)
        self.assertIn("--ep-cat-bg: var(--ep-bg)", block)
        hc_el = css_block(self.css, 'html[data-contrast="high"] .ep .ep-el')
        self.assertIn("border: 2px solid", hc_el)
        hc_selected = css_block(self.css, 'html[data-contrast="high"] .ep .ep-el.is-selected,\nhtml[data-contrast="high"] .ep .ep-el.is-selected:hover')
        self.assertTrue(hc_selected or "outline: 3px solid" in self.css)

    def test_focus_styles_are_visible(self):
        self.assertIn(".ep-el:focus-visible", self.css)
        self.assertIn("outline: 2px solid var(--ep-primary)", self.css)
        self.assertIn("outline: 3px solid var(--ep-text)", self.css)


class ElementPickerComponentStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = COMPONENT_JS.read_text(encoding="utf-8")
        cls.wiring = WIRING_JS.read_text(encoding="utf-8")
        cls.panel = PANEL_JS.read_text(encoding="utf-8")
        cls.css = STYLE_CSS.read_text(encoding="utf-8")

    def test_exports(self):
        self.assertIn("export class ElementPicker", self.js)
        self.assertIn("export function createElementPicker", self.js)
        self.assertIn("export function insertElementIntoEditor", self.wiring)
        self.assertIn("export function bindElementPickerToEditor", self.wiring)
        self.assertIn("export function initElementPickerPanel", self.panel)
        self.assertIn("export function insertElement", self.panel)
        self.assertIn("insertSymbol", self.panel)

    def test_accessibility_hooks_present(self):
        for needle in ("'role', 'grid'", 'aria-rowcount', 'aria-colcount', 'aria-selected',
                       'aria-live', 'aria-label', 'tabindex', 'aria-pressed', "'role', 'gridcell'",
                       "'role', 'row'", "'role', 'columnheader'", "'role', 'rowheader'"):
            self.assertIn(needle, self.js, needle)

    def test_buttons_have_text_labels(self):
        # Visible text on every control: search clear, chips, placeholders,
        # insert/copy actions and filter reset.
        for label in ("'Clear'", "'Clear filters'", "'Copy symbol'", "Insert ${el.symbol}", "'All'"):
            self.assertIn(label, self.js, label)
        self.assertNotIn('aria-label="Insert"', self.js)
        # No icon-only buttons: the only svg is the decorative search magnifier.
        self.assertEqual(self.js.count("makeSvg("), 2)  # definition + one search icon

    def test_keyboard_and_pointer_wiring(self):
        for needle in ("ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End", "Enter",
                       "Escape", "'/'", "focusin", "keydown", "click"):
            self.assertIn(needle, self.js, needle)

    def test_theme_and_responsive_css(self):
        for needle in ("html[data-theme=\"dark\"]", "html[data-contrast=\"high\"]", "@container",
                       "@media print", ".ep-rowlabel", "grid-template-columns: 20px repeat(18"):
            self.assertIn(needle, self.css, needle)

    def test_events_and_insert_contract(self):
        self.assertIn("element-picker:insert", self.js)
        self.assertIn("element-picker:select", self.js)
        self.assertIn("element-picker:copy", self.js)
        self.assertIn("onInsert", self.js)
        self.assertIn("initialSelection", self.js)

    def test_page_assets_exist(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        for rel in re.findall(r'(?:href|src)="\./([^"]+)"', html):
            target = (INDEX_HTML.parent / rel).resolve()
            self.assertTrue(target.exists(), f"missing asset {rel} -> {target}")

    def test_page_mounts_element_picker(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn("element-picker-mount", html)
        self.assertIn("styles/element-picker.css", html)
        panel = PANEL_JS.read_text(encoding="utf-8")
        self.assertIn("./element-picker.js", panel)


if __name__ == "__main__":
    unittest.main()
