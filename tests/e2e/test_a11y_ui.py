"""Browser checks for the Formularly accessibility layer.

Serves the repository over a local HTTP server and drives the preview page in
headless Chromium. Covers live announcements, shortcut labels, the searchable
shortcut overlay, focus trapping, roving tabindex, reduced motion, theme
contrast and keyboard-only operation.

Run from the project root or from this directory:

    python3 tests/e2e/test_a11y_ui.py

Playwright and its Chromium build are optional; the script exits with status 0
and a SKIP line when they are not installed.
"""
from __future__ import annotations

import functools
import http.server
import math
import os
import socketserver
import sys
import threading
import traceback
from pathlib import Path

_E2E_DIR = Path(__file__).resolve().parent
if str(_E2E_DIR) not in sys.path:
    sys.path.insert(0, str(_E2E_DIR))
from server_support import route_fixtures_async, route_fixtures_sync, running_server, server_summary  # noqa: E402

HERE = Path(__file__).resolve()


def find_repo_root(start: Path) -> Path:
    for parent in [start, *start.parents]:
        if (parent / "app" / "index.html").exists() and (parent / "app" / "js").is_dir():
            return parent
    return start.parents[2]


def find_demo_dir() -> Path:
    override = os.environ.get("A11Y_DEMO_DIR")
    if override:
        return Path(override).resolve()
    for parent in [HERE.parent, *HERE.parents]:
        candidate = parent / "demo" / "index.html"
        if candidate.exists():
            return candidate.parent
        candidate = parent / "fixtures" / "a11y-demo" / "index.html"
        if candidate.exists():
            return candidate.parent
    return HERE.parents[2] / "demo"


REPO_ROOT = find_repo_root(HERE)
DEMO_DIR = find_demo_dir()
try:
    DEMO_PATH = "/" + DEMO_DIR.relative_to(REPO_ROOT).as_posix() + "/"
except ValueError:
    DEMO_PATH = "/demo/"

try:
    from playwright.sync_api import sync_playwright
except Exception as exc:  # pragma: no cover - optional dependency
    print(f"SKIP: Playwright is not available ({exc})")
    sys.exit(0)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def start_server():
    handler = functools.partial(QuietHandler, directory=str(REPO_ROOT))
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


def new_page(browser, url, **context_options):
    context = browser.new_context(viewport={"width": 1280, "height": 900}, **context_options)
    page = context.new_page()
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
    page.on("console", lambda msg: errors.append(f"console: {msg.text}") if msg.type == "error" else None)
    route_fixtures_sync(page, REPO_ROOT)
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_selector("#calc-entry")
    page.wait_for_timeout(120)
    return context, page, errors


def wait_text(page, selector, needle, timeout=2500):
    page.wait_for_function(
        "([selector, needle]) => (document.querySelector(selector)?.textContent || '').includes(needle)",
        arg=[selector, needle],
        timeout=timeout,
    )


def contrast_ratio(page, selector):
    return page.evaluate(
        """(selector) => {
          const parse = value => {
            const m = String(value || '').match(/rgba?\\(([^)]+)\\)/);
            if (!m) return null;
            const parts = m[1].split(',').map(part => parseFloat(part.trim()));
            return { r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1 };
          };
          const luminance = ({ r, g, b }) => {
            const channel = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
            return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
          };
          const el = document.querySelector(selector);
          if (!el) return 0;
          const style = getComputedStyle(el);
          let bg = parse(style.backgroundColor);
          let node = el;
          while ((!bg || bg.a === 0) && node) {
            node = node.parentElement;
            if (node) bg = parse(getComputedStyle(node).backgroundColor);
          }
          if (!bg) bg = { r: 255, g: 255, b: 255, a: 1 };
          const fg = parse(style.color) || { r: 0, g: 0, b: 0, a: 1 };
          const l1 = luminance(fg);
          const l2 = luminance(bg);
          return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
        }""",
        selector,
    )


# ---------------------------------------------------------------------------


def test_initial_render_and_labels(browser, url):
    context, page, errors = new_page(browser, url)
    try:
        assert page.title() == "Formularly — calculator accessibility preview"
        assert errors == [], errors

        svg = page.locator("#math-preview svg")
        assert svg.get_attribute("role") == "img"
        assert svg.get_attribute("aria-label") == "1 over 2 plus x squared"
        assert svg.locator("title").text_content() == "1 over 2 plus x squared"
        assert svg.locator("desc").text_content() == "1 over 2 plus x squared"

        help_btn = page.locator("#open-shortcuts")
        assert help_btn.get_attribute("aria-keyshortcuts") == "F1 ?"
        assert help_btn.locator("kbd.a11y-key-hint").inner_text() == "F1"
        assert "Shortcuts" in help_btn.inner_text()

        calc_btn = page.locator('[data-action="evaluate"]')
        assert calc_btn.get_attribute("aria-keyshortcuts") == "Enter"
        assert calc_btn.locator("kbd.a11y-key-hint").inner_text() == "Enter"

        copy_btn = page.locator('[data-action="copy"]')
        assert "Control+Shift+C" in copy_btn.get_attribute("aria-keyshortcuts")
        assert copy_btn.locator("kbd.a11y-key-hint").inner_text() == "Ctrl+Shift+C"

        insert_btn = page.locator('[data-action="insert"]')
        assert "Alt+Enter" in insert_btn.get_attribute("aria-keyshortcuts")

        polite = page.locator("#a11y-live-polite")
        assertive = page.locator("#a11y-live-assertive")
        assert polite.get_attribute("role") == "status"
        assert polite.get_attribute("aria-live") == "polite"
        assert polite.get_attribute("aria-atomic") == "true"
        assert assertive.get_attribute("role") == "alert"
        assert assertive.get_attribute("aria-live") == "assertive"
        box = polite.bounding_box()
        assert box is not None and box["width"] <= 2 and box["height"] <= 2

        assert page.locator("#calc-keypad button").count() == 20
        assert page.locator("#calc-keypad button[tabindex='0']").count() == 1
    finally:
        context.close()


def test_announcer_and_calculation_flow(browser, url):
    context, page, errors = new_page(browser, url)
    try:
        entry = page.locator("#calc-entry")
        entry.click()
        entry.fill("2+3*4")
        page.keyboard.press("Enter")
        wait_text(page, "#calc-result", "14")
        assert page.locator("#demo-status").inner_text() == "2+3*4 = 14"
        wait_text(page, "#a11y-live-polite", "Result: 2+3*4 equals 14")
        assert page.locator(".demo-history-btn").count() == 1
        label = page.locator(".demo-history-btn").get_attribute("aria-label")
        assert "2+3*4 equals 14" in label

        entry.fill("0.1+0.2")
        page.keyboard.press("Enter")
        wait_text(page, "#calc-result", "0.3")

        entry.fill("1/2")
        page.keyboard.press("Enter")
        wait_text(page, "#calc-result", "0.5")

        # Repeated identical messages still mutate the live region.
        changed = page.evaluate(
            """async () => {
              const announcer = window.demoApp.a11y.announcer;
              announcer.announce('Repeated message');
              await new Promise(resolve => setTimeout(resolve, 90));
              const first = document.getElementById('a11y-live-polite').textContent;
              announcer.announce('Repeated message');
              await new Promise(resolve => setTimeout(resolve, 90));
              const second = document.getElementById('a11y-live-polite').textContent;
              return { first, second };
            }"""
        )
        assert "Repeated message" in changed["first"]
        assert "Repeated message" in changed["second"]
        assert changed["first"] != changed["second"]
        assert errors == [], errors
    finally:
        context.close()


def test_errors_and_clear(browser, url):
    context, page, errors = new_page(browser, url)
    try:
        entry = page.locator("#calc-entry")
        entry.click()
        entry.fill("2+")
        page.keyboard.press("Enter")
        wait_text(page, "#calc-result", "Error")
        assert "Unexpected" in page.locator("#demo-status").inner_text()
        wait_text(page, "#a11y-live-assertive", "Error:")
        assert "position" in page.locator("#a11y-live-assertive").inner_text()

        entry.fill("9/0")
        page.keyboard.press("Enter")
        page.wait_for_timeout(120)
        assert page.locator("#calc-result").inner_text() == "Error"
        wait_text(page, "#a11y-live-assertive", "Division by zero")

        entry.fill("12")
        page.keyboard.press("Escape")
        assert entry.input_value() == ""
        assert page.locator("#calc-result").inner_text() == "0"
        wait_text(page, "#a11y-live-polite", "Entry cleared")
        assert errors == [], errors
    finally:
        context.close()


def test_history_recall_and_history_buttons(browser, url):
    context, page, errors = new_page(browser, url)
    try:
        entry = page.locator("#calc-entry")
        entry.click()
        for expr in ("1+1", "2+2", "3+3"):
            entry.fill(expr)
            page.keyboard.press("Enter")
            page.wait_for_timeout(60)
        assert page.locator(".demo-history-btn").count() == 3

        entry.fill("")
        page.keyboard.press("ArrowUp")
        assert entry.input_value() == "3+3"
        page.keyboard.press("ArrowUp")
        assert entry.input_value() == "2+2"
        page.keyboard.press("ArrowDown")
        assert entry.input_value() == "3+3"
        page.keyboard.press("ArrowDown")
        assert entry.input_value() == ""

        page.locator(".demo-history-btn").nth(2).click()
        assert entry.input_value() == "1+1"
        wait_text(page, "#a11y-live-polite", "Recalled 1+1")
        assert errors == [], errors
    finally:
        context.close()


def test_keyboard_shortcuts_and_overlay_search(browser, url):
    context, page, errors = new_page(browser, url)
    try:
        entry = page.locator("#calc-entry")
        entry.click()
        entry.fill("6*7")
        page.keyboard.press("Enter")
        wait_text(page, "#calc-result", "42")

        # Toggle exact/decimal from the entry without leaving the text field.
        page.keyboard.press("Control+Shift+D")
        wait_text(page, "#demo-status", "Decimal form")
        assert "Decimal" in page.locator("#mode-badge").inner_text()

        # F1 opens the overlay from inside the entry and focuses the search box.
        page.keyboard.press("F1")
        overlay = page.locator(".a11y-overlay")
        page.wait_for_function("() => !document.querySelector('.a11y-overlay').hidden")
        dialog = page.locator(".a11y-dialog")
        assert dialog.get_attribute("role") == "dialog"
        assert dialog.get_attribute("aria-modal") == "true"
        assert page.evaluate("document.activeElement.id") == "a11y-shortcut-overlay-search"
        assert page.locator(".a11y-option").count() >= 10
        groups = [g.upper() for g in page.locator(".a11y-group").all_inner_texts()]
        assert "ACCESSIBILITY" in groups and "CALCULATOR" in groups

        page.keyboard.type("exact")
        page.wait_for_timeout(100)
        labels = page.locator(".a11y-option-label").all_inner_texts()
        assert labels == ["Toggle exact / decimal"]
        assert page.locator(".a11y-status").inner_text() == "1 command"
        active = page.locator("#a11y-shortcut-overlay-search").get_attribute("aria-activedescendant")
        assert active == "a11y-shortcut-overlay-option-0"

        # Enter runs the command and closes the overlay, returning focus to the entry.
        page.keyboard.press("Enter")
        page.wait_for_function("() => document.querySelector('.a11y-overlay').hidden")
        wait_text(page, "#demo-status", "Exact form")
        assert page.evaluate("document.activeElement.id") == "calc-entry"

        # The question-mark shortcut works outside text fields and Esc closes.
        page.locator(".demo-sub").click()
        page.keyboard.press("?")
        page.wait_for_function("() => !document.querySelector('.a11y-overlay').hidden")
        page.keyboard.press("Escape")
        page.wait_for_function("() => document.querySelector('.a11y-overlay').hidden")

        # Command palette shortcut opens the same searchable list.
        page.keyboard.press("Control+/")
        page.wait_for_function("() => !document.querySelector('.a11y-overlay').hidden")
        assert page.locator("#a11y-shortcut-overlay-title").inner_text() == "Command palette"
        page.keyboard.type("cycle angle")
        page.wait_for_timeout(100)
        assert page.locator(".a11y-option-label").all_inner_texts() == ["Cycle angle mode"]
        page.keyboard.press("Enter")
        page.wait_for_function("() => document.querySelector('.a11y-overlay').hidden")
        wait_text(page, "#demo-status", "Angle mode: Radians")
        assert "Radians" in page.locator("#mode-badge").inner_text()
        assert errors == [], errors
    finally:
        context.close()


def test_overlay_navigation_focus_trap_and_click(browser, url):
    context, page, errors = new_page(browser, url)
    try:
        help_btn = page.locator("#open-shortcuts")
        help_btn.focus()
        page.keyboard.press("Enter")
        page.wait_for_function("() => !document.querySelector('.a11y-overlay').hidden")

        search = page.locator("#a11y-shortcut-overlay-search")
        assert page.evaluate("document.activeElement.id") == "a11y-shortcut-overlay-search"
        first = search.get_attribute("aria-activedescendant")
        assert first.endswith("option-0")
        page.keyboard.press("ArrowDown")
        second = search.get_attribute("aria-activedescendant")
        assert second.endswith("option-1") and second != first
        selected = page.locator(".a11y-option[aria-selected='true']")
        assert selected.count() == 1
        page.keyboard.press("End")
        last_index = page.locator(".a11y-option").count() - 1
        assert search.get_attribute("aria-activedescendant").endswith(f"option-{last_index}")
        page.keyboard.press("ArrowDown")
        assert search.get_attribute("aria-activedescendant").endswith("option-0")
        page.keyboard.press("ArrowUp")
        assert search.get_attribute("aria-activedescendant").endswith(f"option-{last_index}")
        page.keyboard.press("Home")
        assert search.get_attribute("aria-activedescendant").endswith("option-0")

        # Focus stays inside the dialog while tabbing.
        for _ in range(12):
            page.keyboard.press("Tab")
            inside = page.evaluate("!!document.activeElement.closest('.a11y-dialog')")
            assert inside, "focus escaped the dialog"
        for _ in range(4):
            page.keyboard.press("Shift+Tab")
            inside = page.evaluate("!!document.activeElement.closest('.a11y-dialog')")
            assert inside, "focus escaped the dialog with Shift+Tab"

        # No-match search shows an empty state and no active descendant.
        search.fill("zzzzzz")
        page.wait_for_timeout(80)
        assert page.locator(".a11y-option").count() == 0
        assert "No commands match" in page.locator(".a11y-empty").inner_text()
        assert page.locator(".a11y-status").inner_text() == "No matching commands"
        assert search.get_attribute("aria-activedescendant") is None
        page.keyboard.press("Enter")  # no-op, keeps the overlay open

        # Escape closes and restores focus to the opener.
        page.keyboard.press("Escape")
        page.wait_for_function("() => document.querySelector('.a11y-overlay').hidden")
        assert page.evaluate("document.activeElement.id") == "open-shortcuts"

        # Mouse selection runs an option and closes the overlay.
        page.keyboard.press("Enter")
        page.wait_for_function("() => !document.querySelector('.a11y-overlay').hidden")
        search.fill("cycle angle")
        page.wait_for_timeout(80)
        page.locator(".a11y-option").click()
        page.wait_for_function("() => document.querySelector('.a11y-overlay').hidden")
        wait_text(page, "#demo-status", "Angle mode: Radians")

        # Backdrop click closes the overlay.
        page.locator("#open-shortcuts").click()
        page.wait_for_function("() => !document.querySelector('.a11y-overlay').hidden")
        page.locator(".a11y-overlay").click(position={"x": 8, "y": 8})
        page.wait_for_function("() => document.querySelector('.a11y-overlay').hidden")
        assert errors == [], errors
    finally:
        context.close()


def test_typing_router_and_keypad_roving(browser, url):
    context, page, errors = new_page(browser, url)
    try:
        # Typing with focus outside a text field goes into the calculator entry.
        page.locator(".demo-sub").click()
        page.keyboard.type("12+3")
        assert page.locator("#calc-entry").input_value() == "12+3"
        page.keyboard.press("Enter")
        wait_text(page, "#calc-result", "15")

        # Roving tabindex: one tab stop, arrows move and wrap, Home/End jump.
        buttons = page.locator("#calc-keypad button")
        first = buttons.nth(0)
        first.focus()
        assert page.evaluate("document.activeElement.textContent") == "7"
        page.keyboard.press("ArrowRight")
        assert page.evaluate("document.activeElement.textContent") == "8"
        assert page.locator("#calc-keypad button[tabindex='0']").count() == 1
        page.keyboard.press("ArrowDown")
        assert page.evaluate("document.activeElement.textContent") == "5"
        page.keyboard.press("End")
        assert page.evaluate("document.activeElement.textContent") == "Backspace"
        page.keyboard.press("ArrowRight")
        assert page.evaluate("document.activeElement.textContent") == "1"
        page.keyboard.press("ArrowLeft")
        assert page.evaluate("document.activeElement.textContent") == "Backspace"
        page.keyboard.press("Home")
        assert page.evaluate("document.activeElement.textContent") == "4"
        page.keyboard.press("ArrowUp")
        assert page.evaluate("document.activeElement.textContent") == "7"
        page.keyboard.press("ArrowLeft")
        assert page.evaluate("document.activeElement.textContent") == "+"
        page.keyboard.press("End")
        assert page.evaluate("document.activeElement.textContent") == "+"
        page.keyboard.press("Home")
        assert page.evaluate("document.activeElement.textContent") == "0"

        # Enter and Space activate the focused key and keep focus on the keypad.
        page.locator("#calc-entry").fill("")
        page.locator("#calc-keypad button").nth(0).focus()
        page.keyboard.press("Enter")
        assert page.locator("#calc-entry").input_value() == "7"
        assert page.evaluate("document.activeElement.textContent") == "7"
        page.keyboard.press("ArrowRight")
        page.keyboard.press(" ")
        assert page.locator("#calc-entry").input_value() == "78"
        assert page.evaluate("document.activeElement.textContent") == "8"

        # Clicking a key inserts at the end of the entry.
        page.locator("#calc-entry").fill("")
        page.locator("#calc-keypad button[data-key='9']").click()
        page.locator("#calc-keypad button[data-key='+']").click()
        page.locator("#calc-keypad button[data-key='1']").click()
        assert page.locator("#calc-entry").input_value() == "9+1"
        page.locator("#calc-entry").focus()
        page.keyboard.press("Enter")
        wait_text(page, "#calc-result", "10")

        # Clear key empties the entry.
        page.locator("#calc-keypad button[data-key='C']").click()
        assert page.locator("#calc-entry").input_value() == ""
        assert errors == [], errors
    finally:
        context.close()


def test_reduced_motion_preference(browser, url):
    context, page, errors = new_page(browser, url)
    try:
        assert page.evaluate("document.documentElement.hasAttribute('data-motion')") is False
        assert page.locator("#toggle-motion").get_attribute("aria-pressed") == "false"
        page.locator("#toggle-motion").click()
        assert page.evaluate("document.documentElement.getAttribute('data-motion')") == "reduce"
        assert page.evaluate("document.documentElement.getAttribute('data-reduce-motion')") == "true"
        assert page.locator("#toggle-motion").get_attribute("aria-pressed") == "true"
        assert page.evaluate("localStorage.getItem('formularly.reduceMotion')") == "true"
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("#calc-entry")
        assert page.evaluate("document.documentElement.getAttribute('data-motion')") == "reduce"
        assert page.locator("#toggle-motion").get_attribute("aria-pressed") == "true"
        page.locator("#toggle-motion").click()
        assert page.evaluate("document.documentElement.hasAttribute('data-motion')") is False
        assert page.evaluate("localStorage.getItem('formularly.reduceMotion')") == "false"
        assert errors == [], errors
    finally:
        context.close()

    # System preference applies until the user overrides it.
    context, page, errors = new_page(browser, url)
    try:
        page.emulate_media(reduced_motion="reduce")
        page.wait_for_timeout(120)
        assert page.evaluate("document.documentElement.getAttribute('data-motion')") == "reduce"
        assert page.locator("#toggle-motion").get_attribute("aria-pressed") == "true"
        assert errors == [], errors
    finally:
        context.close()


def test_theme_contrast(browser, url):
    context, page, errors = new_page(browser, url)
    try:
        page.locator("#open-shortcuts").click()
        page.wait_for_function("() => !document.querySelector('.a11y-overlay').hidden")
        light_dialog = contrast_ratio(page, ".a11y-dialog")
        light_option = contrast_ratio(page, ".a11y-option[aria-selected='true']")
        light_desc = contrast_ratio(page, ".a11y-option-desc")
        assert light_dialog >= 4.5, f"light dialog contrast {light_dialog}"
        assert light_option >= 4.5, f"light selected option contrast {light_option}"
        assert light_desc >= 4.5, f"light description contrast {light_desc}"

        page.keyboard.press("Escape")
        page.locator("#toggle-theme").click()
        assert page.evaluate("document.documentElement.dataset.theme") == "dark"
        assert page.locator("#toggle-theme").inner_text() == "Light mode"
        page.locator("#open-shortcuts").click()
        page.wait_for_function("() => !document.querySelector('.a11y-overlay').hidden")
        dark_dialog = contrast_ratio(page, ".a11y-dialog")
        dark_option = contrast_ratio(page, ".a11y-option[aria-selected='true']")
        dark_desc = contrast_ratio(page, ".a11y-option-desc")
        dark_kbd = contrast_ratio(page, ".a11y-option kbd")
        assert dark_dialog >= 4.5, f"dark dialog contrast {dark_dialog}"
        assert dark_option >= 4.5, f"dark selected option contrast {dark_option}"
        assert dark_desc >= 4.5, f"dark description contrast {dark_desc}"
        assert dark_kbd >= 4.5, f"dark kbd contrast {dark_kbd}"

        page.locator("[data-a11y-close]").first.click()
        page.locator("#toggle-contrast").click()
        assert page.evaluate("document.documentElement.dataset.contrast") == "high"
        page.locator("#open-shortcuts").click()
        page.wait_for_function("() => !document.querySelector('.a11y-overlay').hidden")
        hc_dialog = contrast_ratio(page, ".a11y-dialog")
        hc_option = contrast_ratio(page, ".a11y-option[aria-selected='true']")
        assert hc_dialog >= 7.0, f"high-contrast dark dialog contrast {hc_dialog}"
        assert hc_option >= 7.0, f"high-contrast dark option contrast {hc_option}"
        assert errors == [], errors
    finally:
        context.close()


def test_skip_link_and_focus_visibility(browser, url):
    context, page, errors = new_page(browser, url)
    try:
        page.keyboard.press("Tab")
        active = page.evaluate("({tag: document.activeElement.tagName, cls: document.activeElement.className, text: document.activeElement.textContent})")
        assert "skip-link" in active["cls"], active
        page.wait_for_timeout(220)
        box = page.locator(".skip-link").bounding_box()
        assert box is not None and box["y"] >= 0 and box["x"] >= 0

        # Visible focus ring on an interactive control reached by keyboard.
        page.keyboard.press("Tab")
        outline = page.evaluate(
            """() => {
              const s = getComputedStyle(document.activeElement);
              return { width: s.outlineWidth, style: s.outlineStyle, tag: document.activeElement.tagName };
            }"""
        )
        assert outline["style"] not in ("none", ""), outline
        assert float(outline["width"].replace("px", "")) >= 2, outline
        assert errors == [], errors
    finally:
        context.close()


TESTS = [
    test_initial_render_and_labels,
    test_announcer_and_calculation_flow,
    test_errors_and_clear,
    test_history_recall_and_history_buttons,
    test_keyboard_shortcuts_and_overlay_search,
    test_overlay_navigation_focus_trap_and_click,
    test_typing_router_and_keypad_roving,
    test_reduced_motion_preference,
    test_theme_contrast,
    test_skip_link_and_focus_visibility,
]


def main():
    with running_server(REPO_ROOT, label="a11y_ui") as server:
        print(server_summary(server))
        url = f"{server.base}{DEMO_PATH}"
        passed = 0
        failed = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                for test in TESTS:
                    name = test.__name__
                    try:
                        test(browser, url)
                        passed += 1
                        print(f"PASS  {name}")
                    except Exception:
                        failed.append(name)
                        print(f"FAIL  {name}")
                        traceback.print_exc()
            finally:
                browser.close()
    print(f"\n{passed} passed, {len(failed)} failed, {len(TESTS)} total")
    if failed:
        print("Failed: " + ", ".join(failed))
        return 1
    return 0
if __name__ == "__main__":
    sys.exit(main())
