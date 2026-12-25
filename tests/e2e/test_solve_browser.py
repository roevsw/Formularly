"""Browser checks for the Solve & Steps panel (Playwright, headless Chromium).

Starts the Formularly server and drives the real Solve & Steps panel:

* quadratic, system and differentiation results render as typeset SVG;
* a parse error shows the real service message, never the old generic text;
* an unreachable service shows the offline card with the start command, and
  its Retry button recovers when the service answers again;
* a static host that returns HTML instead of JSON is reported as offline;
* dark mode flips the typeset maths to the theme's light ink;
* Enter runs the calculation and Insert result writes into the editor.

Run with ``python3 tests/e2e/test_solve_browser.py``. Prints SKIP and exits 0
when Playwright or a Chromium build is unavailable.
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

_E2E_DIR = Path(__file__).resolve().parent
if str(_E2E_DIR) not in sys.path:
    sys.path.insert(0, str(_E2E_DIR))
from server_support import route_fixtures_async, route_fixtures_sync, running_server, server_summary  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


def free_port() -> int:
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


async def wait_for_state(page, state: str, timeout: int = 15000) -> None:
    await page.wait_for_function(
        "state => document.querySelector('#solve-result')?.dataset.solveState === state",
        arg=state, timeout=timeout,
    )


async def run_checks(base: str) -> None:
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(viewport={'width': 1500, 'height': 1000})
        page = await ctx.new_page()
        page_errors: list[str] = []
        console_errors: list[str] = []
        page.on('pageerror', lambda e: page_errors.append(str(e)))
        page.on('console', lambda m: console_errors.append(m.text) if m.type == 'error' else None)

        await page.goto(base + '/', wait_until='load')
        await page.wait_for_timeout(600)
        await page.locator('[data-panel="solve"]').click()

        # ---- Quadratic solve: typeset answer and steps ---------------------
        await page.locator('#solve-action').select_option('solve_equation')
        await page.locator('#solve-input').fill('x^2 - 5x + 6 = 0')
        await page.locator('#solve-variable').fill('x')
        await page.locator('#solve-run').click()
        await wait_for_state(page, 'ok')
        result = page.locator('#solve-result')
        assert await result.locator('svg').count() >= 5, 'answer + 4 steps should be SVG'
        text = await result.inner_text()
        assert 'x = 2' in text and '3' in text, text[:300]
        assert 'Compute the discriminant' in text
        assert 'Apply the quadratic formula' in text
        assert '\\frac' not in text and '\\Delta' not in text, text[:500]
        assert await result.locator('.solve-math-fallback').count() == 0
        aria_label = await result.locator('.solve-answer svg[role="img"]').get_attribute('aria-label')
        assert aria_label and 'x=2' in aria_label and '3' in aria_label, aria_label
        assert not await page.locator('#solve-insert-result').is_disabled()

        # ---- Insert result writes real maths into the editor ---------------
        await page.locator('#solve-insert-result').click()
        await page.wait_for_timeout(300)
        latex_value = await page.locator('#latex-input').input_value()
        compact = latex_value.replace(' ', '').replace('\\quad', '')
        assert 'x=2,x=3' in compact, latex_value

        # ---- System solve ---------------------------------------------------
        await page.locator('#solve-input').fill('2x + y = 5; x - y = 1')
        await page.locator('#solve-run').click()
        await wait_for_state(page, 'ok')
        sys_text = await page.locator('#solve-result').inner_text()
        assert 'Write the system of equations' in sys_text and 'Reduce the matrix' in sys_text, sys_text[:300]
        assert 'x=2' in sys_text.replace(' ', '') and 'y=1' in sys_text.replace(' ', ''), sys_text
        assert '\\begin{cases}' not in sys_text

        # ---- Differentiation: operator and rule names typeset ---------------
        await page.locator('#solve-action').select_option('differentiate')
        await page.locator('#solve-input').fill('x*sin(x)')
        await page.locator('#solve-input').press('Enter')
        await wait_for_state(page, 'ok')
        diff_text = await page.locator('#solve-result').inner_text()
        assert '**' not in diff_text, diff_text[:400]
        assert await page.locator('#solve-result svg').count() >= 1
        diff_latex = await page.locator('#solve-result .solve-math').first.get_attribute('data-latex')
        assert diff_latex and 'sin' in diff_latex and 'cos' in diff_latex, diff_latex
        assert '\\frac' not in diff_text

        # ---- Complex roots are found and typeset ----------------------------
        await page.locator('#solve-action').select_option('solve_equation')
        await page.locator('#solve-input').fill('x^2 + 1 = 0')
        await page.locator('#solve-run').click()
        await wait_for_state(page, 'ok')
        complex_text = await page.locator('#solve-result').inner_text()
        assert 'No solutions found' not in complex_text, complex_text[:300]
        assert 'i' in complex_text, complex_text[:300]

        # ---- Suggest next step: summary prose + typeset steps ----------------
        await page.locator('#solve-action').select_option('suggest_next_step')
        await page.locator('#solve-input').fill('x^2 - 5x + 6 = 0')
        await page.locator('#solve-run').click()
        await wait_for_state(page, 'ok')
        suggest_text = await page.locator('#solve-result').inner_text()
        assert 'Suggested next step' in suggest_text, suggest_text[:300]
        assert '\\frac' not in suggest_text, suggest_text[:300]
        assert await page.locator('#solve-result svg').count() >= 3

        # ---- Unit conversion: the unit is typeset as text --------------------
        await page.locator('#solve-action').select_option('convert_units')
        assert await page.locator('#solve-extra-wrap').is_visible()
        await page.locator('#solve-input').fill('10 km to miles')
        await page.locator('#solve-run').click()
        await wait_for_state(page, 'ok')
        unit_latex = await page.locator('#solve-result .solve-math').first.get_attribute('data-latex')
        assert 'miles' in unit_latex or '\\text{mi}' in unit_latex, unit_latex
        await page.locator('#solve-action').select_option('solve_equation')

        # ---- Parse error shows the real reason ------------------------------
        await page.locator('#solve-action').select_option('solve_equation')
        await page.locator('#solve-input').fill('x^2 + = 0')
        await page.locator('#solve-run').click()
        await wait_for_state(page, 'error')
        assert await result.get_attribute('data-error-kind') == 'parse'
        assert await result.get_attribute('data-error-code') in ('parse_error', 'unexpected_token')
        err_text = await result.inner_text()
        assert 'Could not parse the input' in err_text, err_text
        assert 'unexpected' in err_text.lower(), err_text
        assert 'Could not reach the compute service' not in err_text
        assert await page.locator('#solve-insert-result').is_disabled()
        assert await result.locator('[data-solve-focus-input]').count() == 1
        await result.locator('[data-solve-focus-input]').click()
        assert await page.evaluate("document.activeElement && document.activeElement.id") == 'solve-input'

        # ---- Offline: network failure shows the start command + Retry -------
        async def abort_route(route):
            await route.abort()

        await page.route('**/api/tools/call', abort_route)
        await page.locator('#solve-input').fill('x^2 - 5x + 6 = 0')
        await page.locator('#solve-run').click()
        await wait_for_state(page, 'error')
        assert await result.get_attribute('data-error-kind') == 'offline'
        offline_text = await result.inner_text()
        assert 'Compute service unavailable' in offline_text, offline_text
        assert 'formularly serve' in offline_text, offline_text
        assert await result.locator('[data-solve-retry]').count() == 1
        sb_text = await page.evaluate('document.querySelector("#sb-server").textContent')
        assert 'offline' in sb_text.lower() or 'Static' in sb_text, sb_text
        await page.unroute('**/api/tools/call', abort_route)
        await result.locator('[data-solve-retry]').click()
        await wait_for_state(page, 'ok')
        assert 'x = 2' in await result.inner_text()

        # ---- Static host returning HTML for the API -------------------------
        async def html_route(route):
            await route.fulfill(status=404, content_type='text/html', body='<!doctype html><html><body>Not found</body></html>')

        await page.route('**/api/tools/call', html_route)
        await page.locator('#solve-run').click()
        await wait_for_state(page, 'error')
        assert await result.get_attribute('data-error-kind') == 'offline'
        static_text = await result.inner_text()
        assert 'Compute service unavailable' in static_text
        assert 'formularly serve' in static_text
        await page.unroute('**/api/tools/call', html_route)

        # ---- Dark mode: typeset maths uses the light theme ink ---------------
        await page.locator('#solve-input').fill('x^2 - 5x + 6 = 0')
        await page.locator('#solve-run').click()
        await wait_for_state(page, 'ok')
        await page.evaluate("document.documentElement.dataset.theme = 'dark'")
        await page.wait_for_timeout(150)
        ink = await page.evaluate("""() => {
          const t = document.querySelector('#solve-result .solve-answer svg text');
          return t ? getComputedStyle(t).fill : '';
        }""")
        assert ink in ('rgb(241, 245, 249)', 'rgb(237, 242, 251)'), f'dark ink was {ink}'
        assert await page.evaluate('getComputedStyle(document.querySelector("#solve-result .solve-answer .solve-math")).color') in ('rgb(241, 245, 249)', 'rgb(237, 242, 251)')
        await page.evaluate("document.documentElement.dataset.theme = 'light'")

        # ---- High contrast keeps borders and readable ink --------------------
        await page.evaluate("document.documentElement.dataset.contrast = 'high'")
        border = await page.evaluate("getComputedStyle(document.querySelector('#solve-result .solve-answer .solve-math')).borderTopColor")
        assert border == 'rgb(0, 0, 0)', border
        await page.evaluate("delete document.documentElement.dataset.contrast")

        # The aborted/404 routes above intentionally log a failed request.
        unexpected_console = [m for m in console_errors if 'Failed to load resource' not in m]
        assert not page_errors, f'page errors: {page_errors}'
        assert not unexpected_console, f'console errors: {unexpected_console}'
        await browser.close()


def main() -> int:
    try:
        import playwright  # noqa: F401
    except Exception:
        print('SKIP: playwright is not installed')
        return 0
    with running_server(REPO, label='solve_browser') as server:
        print(server_summary(server))
        try:
            asyncio.run(run_checks(server.base))
        except Exception as exc:
            text = str(exc)
            if 'Executable doesn' in text or 'BrowserType.launch' in text:
                print('SKIP: chromium is not installed for Playwright:', exc)
                return 0
            raise
    print('Solve browser checks passed')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
