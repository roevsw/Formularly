#!/usr/bin/env python3
"""Browser check for the Word and PowerPoint task panes in preview mode.

Serves the repository tree (app and office) and drives Chromium through the
real task pane pages. The calculation card is exercised end to end: local exact
arithmetic, offline chemistry balancing, service-backed solving with typeset
steps, the unavailable-service message, dark mode and the PowerPoint flow.
Skips cleanly when Playwright is not installed.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve()
REPO_ROOT = HERE.parents[2]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from server_support import running_server, server_summary  # noqa: E402


def wait_contains(page, selector: str, text: str, timeout: int = 8000) -> None:
    page.wait_for_function(
        "([sel, sub]) => { const el = document.querySelector(sel); return !!el && (el.textContent || '').includes(sub); }",
        arg=[selector, text],
        timeout=timeout,
    )

CALC_TIMEOUT_MS = 35000


def wait_contains(page, selector: str, text: str, timeout: int = 8000) -> None:
    page.wait_for_function(
        "([sel, sub]) => { const el = document.querySelector(sel); return !!el && (el.textContent || '').includes(sub); }",
        arg=[selector, text],
        timeout=timeout,
    )


def wait_calculation(page, selector: str, text: str, timeout: int = CALC_TIMEOUT_MS) -> None:
    """Wait until the calculation card shows the expected text or a terminal error.

    Service-backed calculations allow the panel's full request budget instead of
    the short UI timeout, and an error is reported immediately with the message
    and result text rather than waiting for the whole timeout.
    """
    script = """([sel, sub]) => {
        const el = document.querySelector(sel);
        const value = el ? (el.textContent || '') : '';
        if (value.includes(sub)) return { ok: true, text: value };
        const msg = document.querySelector('#calc-msg');
        const errorClass = !!msg && String(msg.className || '').split(/\\s+/).includes('error');
        const errorBox = document.querySelector('#calc-result .calc-error');
        if (errorClass || errorBox) {
            return {
                ok: false,
                text: value,
                message: msg ? (msg.textContent || '') : '',
                result: (document.querySelector('#calc-result')?.innerText || '').slice(0, 600),
            };
        }
        return false;
    }"""
    try:
        handle = page.wait_for_function(
            script,
            arg=[selector, text],
            timeout=timeout,
            polling=100,
        )
        state = handle.json_value()
    except Exception as exc:
        detail = page.evaluate(
            """() => ({
                message: (document.querySelector('#calc-msg')?.textContent || ''),
                result: (document.querySelector('#calc-result')?.innerText || '').slice(0, 600),
            })"""
        )
        raise AssertionError(
            f"Timed out after {timeout} ms waiting for {text!r} in {selector}; "
            f"message={detail.get('message')!r}; result={detail.get('result')!r}"
        ) from exc
    if not state.get("ok"):
        raise AssertionError(
            f"Calculation ended in an error while waiting for {text!r} in {selector}: "
            f"message={state.get('message')!r}; result={state.get('result')!r}"
        )



def run() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        print("Playwright is not installed — skipping task pane browser check.")
        return 0

    checks = 0

    def check(condition: bool, label: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            raise AssertionError(label)

    with running_server(REPO_ROOT, label="office_taskpane") as server:
        print(server_summary(server))
        base = server.base
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(color_scheme="light", permissions=["clipboard-read", "clipboard-write"])
            errors: list[str] = []

            def instrument(page, allow_aborted_request=False):
                def on_console(msg):
                    if msg.type != "error":
                        return
                    if allow_aborted_request and "Failed to load resource" in msg.text:
                        return
                    errors.append(f"console: {msg.text}")
                page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
                page.on("console", on_console)
                page.route(
                    "https://appsforoffice.microsoft.com/**",
                    lambda route: route.fulfill(status=200, content_type="application/javascript", body="/* offline test host */"),
                )

            # --- Word task pane ------------------------------------------------
            page = context.new_page()
            instrument(page)
            page.goto(base + "/office/word-addin/taskpane.html")
            page.wait_for_function("document.getElementById('host-badge')?.textContent.includes('preview mode')")
            check(page.locator("button").count() >= 8, "Word task pane renders its text-labelled buttons")

            # input preview typesets as SVG
            page.fill("#calc-input", "\\frac{1}{2}")
            page.wait_for_selector("#calc-input-preview svg", timeout=5000)
            check(page.locator("#calc-input-preview svg").count() == 1, "input preview renders typeset maths")

            # local exact arithmetic
            page.fill("#calc-input", "1/3 + 1/6")
            page.click("#btn-calc-run")
            page.wait_for_selector("#calc-result .calc-result-math svg", timeout=5000)
            wait_contains(page, "#calc-msg", "Calculated locally.")
            result_html = page.inner_html("#calc-result")
            check("\\frac{1}{2}" in result_html, "exact fraction 1/2 is rendered as typeset maths")
            check("= 0.5" in page.inner_text("#calc-result"), "decimal value 0.5 is shown beside the exact result")

            # 0.1 + 0.2 stays exact
            page.fill("#calc-input", "0.1 + 0.2")
            page.click("#btn-calc-run")
            wait_contains(page, "#calc-msg", "Calculated locally.")
            check("0.30000000000000004" not in page.inner_text("#calc-result"), "no floating point artefact for 0.1 + 0.2")
            check("= 0.3" in page.inner_text("#calc-result"), "0.1 + 0.2 shows 0.3")

            # offline chemistry balancing
            page.fill("#calc-input", "\\ce{CH4 + O2 -> CO2 + H2O}")
            page.click("#btn-calc-run")
            page.wait_for_selector("#calc-result .calc-result-math svg", timeout=5000)
            wait_contains(page, "#calc-result", "CH4 + 2O2 -> CO2 + 2H2O")
            wait_contains(page, "#calc-msg", "Calculated locally.")
            check(page.locator("#calc-result .calc-step-math svg").count() >= 1, "chemistry steps are typeset, not raw LaTeX")

            # service-backed solving with the embedded engine's steps
            page.fill("#calc-input", "x^2 - 5x + 6 = 0")
            page.click("#btn-calc-run")
            wait_calculation(page, "#calc-msg", "Calculated by the Formularly service.")
            page.wait_for_selector("#calc-result .calc-result-math svg", timeout=8000)
            result_html = page.inner_html("#calc-result")
            check("x = 2" in result_html and "x = 3" in result_html, "solver result x = 2, x = 3 is shown")
            step_count = page.locator("#calc-result .calc-step").count()
            check(step_count >= 3, f"solver returns typeset steps (got {step_count})")
            check(page.locator("#calc-result .calc-step-math svg").count() >= 3, "each solver step renders an SVG")
            step_text = " ".join(page.locator("#calc-result .calc-step").all_inner_texts())
            check("\\frac" not in step_text and "\\Delta" not in step_text, "steps do not expose raw LaTeX commands as text")

            # product prediction is provided by the service
            page.fill("#calc-input", "CH4 + O2 ->")
            page.click("#btn-calc-run")
            wait_calculation(page, "#calc-result", "CO2")
            check("Could not reach the compute service" not in page.inner_text("#calc-result"), "prediction is not reported as an unreachable service")

            # preview-mode insert explains instead of failing silently
            page.fill("#calc-input", "2+3*4")
            page.click("#btn-calc-run")
            page.wait_for_selector("#calc-result .calc-result-math svg", timeout=5000)
            page.click("#btn-calc-insert")
            wait_contains(page, "#calc-msg", "Preview mode")

            # "Use in equation box" moves the result into the LaTeX editor
            page.click("#btn-calc-use")
            wait_contains(page, "#calc-msg", "Moved the result into the equation box.")
            check(page.input_value("#latex") == "14", "result LaTeX is moved into the equation box")
            page.wait_for_selector("#preview svg", timeout=5000)

            # copy LaTeX reaches the clipboard
            page.click("#btn-calc-copy")
            wait_contains(page, "#calc-msg", "Copied the LaTeX source.")
            copied = page.evaluate("navigator.clipboard.readText()")
            check(copied == "14", f"clipboard holds the result LaTeX (got {copied!r})")

            # angle selector
            page.fill("#calc-input", "sin(30)")
            page.select_option("#calc-angle", "deg")
            page.click("#btn-calc-run")
            page.wait_for_selector("#calc-result .calc-result-math svg", timeout=5000)
            check("= 0.5" in page.inner_text("#calc-result"), "sin(30) in degrees gives 1/2 = 0.5")
            page.fill("#calc-input", "sin(90)")
            page.select_option("#calc-angle", "rad")
            page.click("#btn-calc-run")
            wait_contains(page, "#calc-result", "\u2248 0.893996663601")

            # action selector: differentiate uses the service
            page.select_option("#calc-angle", "deg")
            page.select_option("#calc-action", "differentiate")
            page.fill("#calc-input", "x*sin(x)")
            page.click("#btn-calc-run")
            wait_calculation(page, "#calc-msg", "Calculated by the Formularly service.")
            page.wait_for_selector("#calc-result .calc-result-math svg", timeout=8000)
            check("cos" in page.inner_html("#calc-result"), "differentiation result is typeset")

            # ribbon action URL auto-runs the calculation flow
            page2 = context.new_page()
            instrument(page2)
            page2.goto(base + "/office/word-addin/taskpane.html?action=calculate")
            wait_contains(page2, "#calc-msg", "Preview mode", timeout=4000)

            # --- PowerPoint task pane -----------------------------------------
            ppt = context.new_page()
            instrument(ppt)
            ppt.goto(base + "/office/powerpoint-addin/taskpane.html")
            ppt.wait_for_function("document.getElementById('host-badge')?.textContent.includes('preview mode')")
            check(ppt.locator("#btn-calc-replace").count() == 0, "PowerPoint flow has no replace action")
            check("new slide" in ppt.inner_text("#btn-calc-insert"), "PowerPoint insert button names the slide action")
            ppt.fill("#calc-input", "2+3*4")
            ppt.click("#btn-calc-run")
            ppt.wait_for_selector("#calc-result .calc-result-math svg", timeout=5000)
            check("14" in ppt.inner_html("#calc-result"), "PowerPoint pane calculates arithmetic")
            ppt.click("#btn-calc-insert")
            wait_contains(ppt, "#calc-msg", "Preview mode")
            check("PowerPoint" in ppt.inner_text("#calc-msg"), "PowerPoint preview message names the host")

            # --- dark mode -----------------------------------------------------
            dark_ctx = browser.new_context(color_scheme="dark")
            dark = dark_ctx.new_page()
            instrument(dark)
            dark.goto(base + "/office/word-addin/taskpane.html")
            dark.wait_for_function("document.getElementById('host-badge')?.textContent.includes('preview mode')")
            dark.fill("#calc-input", "1/2 + 1/4")
            dark.click("#btn-calc-run")
            dark.wait_for_selector("#calc-result .calc-result-math svg", timeout=5000)
            dark_html = dark.inner_html("#calc-result .calc-result-math")
            check('fill="#f1f5f9"' in dark_html, "dark mode typesets results in light ink")
            dark_ctx.close()

            # --- unavailable service ------------------------------------------
            offline = context.new_page()
            instrument(offline, allow_aborted_request=True)
            offline.route("**/api/tools/call", lambda route: route.abort())
            offline.goto(base + "/office/word-addin/taskpane.html")
            offline.wait_for_function("document.getElementById('host-badge')?.textContent.includes('preview mode')")
            offline.fill("#calc-input", "x^2 - 1 = 0")
            offline.click("#btn-calc-run")
            wait_contains(offline, "#calc-result", "Formularly service unavailable")
            wait_contains(offline, "#calc-result", "formularly serve")
            check("Could not reach the compute service" not in offline.inner_text("#calc-result"), "unavailable service uses the specific message")

            check(not errors, "no browser errors: " + "; ".join(errors[:5]))
            browser.close()

    print(f"Office task pane browser checks passed: {checks}")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
