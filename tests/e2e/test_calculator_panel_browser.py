"""Browser checks for the calculator panel with the unified computation core.

Serves the repository over a local HTTP server, mounts the calculator panel in
headless Chromium and checks evaluation, natural-display preview, history,
memory, error reporting and editor insertion through the real DOM.

Run from the project root:

    python3 tests/e2e/test_calculator_panel_browser.py

Playwright and its Chromium build are optional; the script exits with status 0
and a SKIP line when they are not installed.
"""
from __future__ import annotations

import functools
import http.server
import socketserver
import sys
import threading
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


REPO_ROOT = find_repo_root(HERE)
FIXTURE = "tests/fixtures/calculator-panel-demo.html"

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


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def run_checks(page):
    page.wait_for_function("() => window.__ready === true")
    check(page.locator("#host [data-calc-root]").count() == 1, "panel mounted")

    def evaluate(expr):
        return page.evaluate("(expr) => window.__calc.evaluate(expr)", expr)

    def result_text(selector):
        return page.locator(selector).inner_text().strip()

    cases = [
        ("1/3 + 1/6", "1/2", "0.5"),
        ("0.1+0.2", "0.3", "3/10"),
        ("2+3×4", "14", None),
        ("sqrt(-4)", "2i", None),
        ("1/2(4+4)", "4", None),
        ("variancep(1,2,3)", "2/3", "0.666666666667"),
        ("(-8)^(1/3)", "-2", None),
        ("20!", "2432902008176640000", "2.43290200818e+18"),
    ]
    for expr, main, alt in cases:
        report = evaluate(expr)
        check(report.get("ok") is True, f"{expr} failed: {report.get('error')}")
        check(result_text("[data-calc-result-main]") == main, f"{expr} main: {result_text('[data-calc-result-main]')}")
        if alt is not None:
            check(alt in result_text("[data-calc-result-alt]"), f"{expr} alt: {result_text('[data-calc-result-alt]')}")

    solved = evaluate("x^2-5x+6=0")
    check(solved.get("ok") is True and solved.get("type") == "solution", "quadratic solves through the advanced path")
    check("x = 2" in result_text("[data-calc-result-main]"), "quadratic solutions shown")
    check("3" in result_text("[data-calc-result-main]"), "second quadratic root shown")

    matrix = evaluate("inv([[1,2],[3,4]])")
    check(matrix.get("ok") is True, "matrix inverse evaluates")
    check("-2" in result_text("[data-calc-result-main]"), "matrix values shown")

    page.locator("#calc-entry").fill("\\frac{1}{2}+\\frac{1}{3}")
    page.wait_for_timeout(200)
    check(page.locator("[data-calc-preview] svg").count() >= 1, "natural preview renders typeset maths")
    page.locator("#calc-entry").press("Enter")
    page.wait_for_timeout(150)
    check(result_text("[data-calc-result-main]") == "5/6", "preview expression evaluates")
    check(len(page.evaluate("() => window.__inserted")) == 0, "insert has not run yet")
    page.locator('[data-calc-action="insert"]').click()
    page.wait_for_timeout(100)
    inserted = page.evaluate("() => window.__inserted")
    check(inserted and "\\frac{5}{6}" in inserted[-1], f"result inserted as LaTeX: {inserted}")

    page.locator("#calc-entry").fill("2+3")
    page.locator("#calc-entry").press("Enter")
    page.wait_for_timeout(100)
    page.locator('.ckp-tab[data-tab="memory"]').click()
    page.locator('[data-key="memory-store"]').click()
    page.wait_for_timeout(80)
    check(result_text("[data-calc-meta-memory]") == "M = 5", "memory stores the result")
    evaluate("memory+1")
    check(result_text("[data-calc-result-main]") == "6", "memory is readable from expressions")

    history_items = page.locator(".calc-history-item").count()
    check(history_items >= 10, f"history tape keeps entries ({history_items})")
    page.locator(".calc-history-item [data-history-load]").first.click()
    page.wait_for_timeout(80)
    check(page.locator("#calc-entry").input_value() != "", "history entry loads into the entry")

    evaluate("1/0")
    error_text = result_text("[data-calc-error]")
    check("Division by zero" in error_text, f"division by zero error shown: {error_text}")

    page.locator('[data-calc-angle="rad"]').click()
    page.wait_for_timeout(80)
    check(page.locator('[data-calc-angle="rad"]').get_attribute("aria-pressed") == "true", "angle mode toggles")
    page.locator('[data-calc-angle="deg"]').click()


def main():
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        print(f"SKIP: Playwright is not available ({exc})")
        return 0
    with running_server(REPO_ROOT, label="calculator_panel") as server:
        print(server_summary(server))
        url = f"{server.base}/{FIXTURE}"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                context = browser.new_context(viewport={"width": 1280, "height": 1000})
                page = context.new_page()
                page.set_default_timeout(5000)
                route_fixtures_sync(page, REPO_ROOT)
                errors = []
                page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
                page.on("console", lambda msg: errors.append(f"console: {msg.text}") if msg.type == "error" else None)
                page.goto(url, wait_until="domcontentloaded")
                try:
                    run_checks(page)
                except Exception:
                    if errors:
                        print("Page errors:", errors[:5])
                    raise
                check(errors == [], f"browser errors: {errors[:5]}")
                browser.close()
        except Exception as exc:
            if "Executable doesn" in str(exc) or "BrowserType.launch" in str(exc):
                print(f"SKIP: chromium is not available for Playwright ({exc})")
                return 0
            raise
    print("Calculator panel browser checks passed")
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
