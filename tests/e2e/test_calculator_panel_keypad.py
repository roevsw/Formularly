"""Browser checks for the calculator workspace panel and scientific keypad.

Serves the repository over a local HTTP server and drives the Calculator tab
in headless Chromium: the 128-key keypad renders inside the panel, key and
mode-bar actions reach the calculator engine, the natural-display entry keeps
the caret inside inserted templates, memory and history stay in sync, and the
workspace shortcuts respect the visible panel.
"""
from __future__ import annotations

import functools
import http.server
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
ROOT = HERE.parents[2]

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
    handler = functools.partial(QuietHandler, directory=str(ROOT))
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


def text_of(page, selector):
    return page.locator(selector).inner_text()


def entry_value(page):
    return page.locator("#calc-entry").input_value()


def key(page, key_id):
    return page.locator(f'.ckp-key[data-key="{key_id}"]')


def mode_value(page, item_id):
    return page.locator(f'.ckp-mode-btn[data-mode-key="{item_id}"] [data-mode-value]').inner_text()


def main():
    failures = []
    with running_server(ROOT, label="calculator_keypad") as srv:
        print(server_summary(srv))
        base = srv.base
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                context = browser.new_context(viewport={"width": 1500, "height": 1000})
                page = context.new_page()
                page.set_default_timeout(6000)
                errors = []
                page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
                page.on("console", lambda msg: errors.append(f"console: {msg.text}")
                        if msg.type == "error" and "Failed to load resource" not in msg.text
                        else None)
                page.on("response", lambda response: errors.append(f"http {response.status}: {response.url}")
                        if response.status >= 400 and "/api/" not in response.url
                        else None)
                page.goto(f"{base}/app/index.html", wait_until="domcontentloaded")
                page.wait_for_selector("[data-panel='calculator']")
                page.locator('[data-panel="calculator"]').click()
                page.wait_for_selector('[data-calc-keypad] .ckp-key')

                # The 128-key keypad replaces the compact key groups.
                assert page.locator(".ckp-key").count() == 128
                assert page.locator(".ckp-mode-btn").count() == 6
                assert page.locator(".ckp-tab").count() == 6
                assert page.locator(".calc-key-group").count() == 0
                mount = page.locator("[data-calc-keypad]")
                assert "ckp" in (mount.get_attribute("class") or "").split()
                assert mount.get_attribute("role") == "group"
                assert mount.get_attribute("aria-label") == "Calculator keypad"
                assert page.locator(".ckp-announcer[role='status']").count() == 1
                for label in page.locator(".ckp-key").evaluate_all(
                    "els => els.map(el => [el.getAttribute('aria-label'), el.getAttribute('title')])"
                ):
                    assert label[0] and label[0].strip(), "key has an accessible name"
                    assert label[1] and label[1].strip(), "key has a tooltip"

                # Focus the natural-display entry and build 2 + 3 × 4 with the keypad.
                page.locator(".calc-natural-entry-display").click()
                page.wait_for_timeout(80)
                for key_id in ["digit2", "add", "digit3", "multiply", "digit4"]:
                    key(page, key_id).click()
                assert entry_value(page) == "2+3×4"
                key(page, "evaluate").click()
                page.wait_for_function("document.querySelector('[data-calc-result-main]').textContent === '14'")
                assert page.locator(".calc-history-item").count() >= 1

                # Templates keep the caret inside the inserted parentheses, including
                # the mirror kept by the natural-display entry line.
                key(page, "clear").click()
                page.locator('.ckp-tab[data-tab="functions"]').click()
                key(page, "sin").click()
                page.wait_for_timeout(80)
                assert entry_value(page) == "sin()"
                assert page.evaluate("document.querySelector('#calc-entry').selectionStart") == 4
                natural = page.evaluate(
                    "(() => { const e = window.EquationEditor?.api?.calculator?.naturalEntry; "
                    "const s = e && e.getState(); return s ? [s.text, s.caret] : null; })()"
                )
                assert natural == ["sin()", 4], natural
                page.keyboard.type("30")
                page.wait_for_timeout(80)
                assert entry_value(page) == "sin(30)"
                natural = page.evaluate(
                    "(() => { const e = window.EquationEditor?.api?.calculator?.naturalEntry; "
                    "const s = e && e.getState(); return s ? [s.text, s.caret] : null; })()"
                )
                assert natural == ["sin(30)", 6], natural
                page.keyboard.press("Enter")
                page.wait_for_function("document.querySelector('[data-calc-result-main]').textContent === '1/2'")

                # Header controls and the keypad mode bar follow each other.
                page.locator('[data-calc-angle="rad"]').click()
                assert mode_value(page, "bar-angle") == "RAD"
                page.locator('.ckp-mode-btn[data-mode-key="bar-angle"]').click()
                assert page.locator('[data-calc-angle="grad"]').get_attribute("aria-pressed") == "true"
                page.locator('.ckp-tab[data-tab="modes"]').click()
                key(page, "mode-precision-inc").click()
                assert page.locator("[data-calc-precision]").input_value() == "13"
                assert mode_value(page, "bar-precision") == "13"

                # Base mode formats integer results and returns to decimal.
                key(page, "mode-base-hex").click()
                page.evaluate("window.EquationEditor.api.calculator.setExpression('255+1'); window.EquationEditor.api.calculator.submit();")
                page.wait_for_function("document.querySelector('[data-calc-result-main]').textContent === '0x100'")
                key(page, "mode-base-dec").click()
                page.wait_for_function("document.querySelector('[data-calc-result-main]').textContent === '256'")

                # Memory register lives in the panel and recalls into the entry.
                page.evaluate("window.EquationEditor.api.calculator.setExpression('12.5'); window.EquationEditor.api.calculator.submit();")
                page.locator('.ckp-tab[data-tab="memory"]').click()
                key(page, "memory-store").click()
                assert "25/2" in text_of(page, "[data-calc-memory]")
                assert mode_value(page, "bar-memory") == "12.5"
                page.evaluate("window.EquationEditor.api.calculator.clearEntry()")
                key(page, "memory-recall").click()
                assert entry_value(page) == "25/2"
                key(page, "memory-clear").click()
                assert text_of(page, "[data-calc-memory]") == "0"

                # Legacy controller key identifiers still work.
                legacy = page.evaluate(
                    "(() => { const c = window.EquationEditor.api.calculator; c.clearEntry(); "
                    "c.handleKey('7'); c.handleKey('add'); c.handleKey('8'); c.handleKey('eq'); "
                    "return [c.getExpression(), c.getState().result?.display]; })()"
                )
                assert legacy == ["7+8", "15"], legacy

                # Shortcuts switch tabs from the entry, while the hidden panel ignores them.
                page.locator(".calc-natural-entry-display").click()
                page.keyboard.press("Alt+2")
                page.wait_for_function(
                    "document.querySelector('.ckp-tab[aria-selected=\"true\"]')?.dataset.tab === 'functions'"
                )
                page.keyboard.press("Alt+1")
                page.wait_for_function(
                    "document.querySelector('.ckp-tab[aria-selected=\"true\"]')?.dataset.tab === 'basic'"
                )
                page.locator('[data-panel="chemistry"]').click()
                page.wait_for_timeout(80)
                page.keyboard.press("Alt+2")
                page.wait_for_timeout(80)
                assert page.evaluate(
                    "document.querySelector('[data-calc-keypad] .ckp-tab[aria-selected=\"true\"]')?.dataset.tab"
                ) == "basic"
                page.locator('[data-panel="calculator"]').click()
                page.wait_for_timeout(80)

                # Arrow keys move focus inside a key group.
                first = key(page, "digit7")
                first.focus()
                page.keyboard.press("ArrowRight")
                focused = page.evaluate("document.activeElement?.dataset?.key")
                assert focused == "digit8", focused

                assert not errors, errors
                browser.close()
        except Exception as exc:  # pragma: no cover - exercised by the runner
            failures.append(exc)
    if failures:
        traceback.print_exception(failures[0])
        print(f"FAIL: {failures[0]}")
        raise SystemExit(1)
    print("OK: calculator panel keypad")


if __name__ == "__main__":
    main()
