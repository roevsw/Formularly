"""Browser checks for editor UI defaults: symbol palette, theme label and Maxwell entry.

Starts the Formularly server on a free port and drives the editor in headless
Chromium. Playwright and its Chromium build are optional; the script exits with
status 0 and a SKIP line when they are not installed.
"""

from __future__ import annotations

import asyncio
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

_E2E_DIR = Path(__file__).resolve().parent
if str(_E2E_DIR) not in sys.path:
    sys.path.insert(0, str(_E2E_DIR))
from server_support import route_fixtures_async, route_fixtures_sync, running_server, show_palettes, server_summary  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


async def run(base: str) -> None:
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1600, "height": 1000})
        await show_palettes(context)
        page = await context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        await page.goto(base + "/", wait_until="load")
        await page.wait_for_timeout(900)

        # The symbol palette opens with common maths symbols.
        chars = await page.locator(".symbol-btn").evaluate_all(
            "els => els.map(el => el.dataset.char)"
        )
        assert len(chars) >= 100, len(chars)
        assert chars[0] == "π", chars[:12]
        for ch in ["∞", "±", "×", "÷", "√", "∑", "∫", "∂", "∇", "α", "β", "θ", "λ", "μ", "σ", "ω", "Δ"]:
            assert ch in chars[:120], ch
        for ch in ["#", "$", "%", "&", "_", "{", "|", "}", "\u0370", "\u0371", "\u0372"]:
            assert ch not in chars[:120], ch

        # Demoted symbols remain searchable.
        search = page.locator("#symbol-search")
        await search.fill("archaic sampi")
        await page.wait_for_timeout(350)
        found = await page.locator(".symbol-btn").evaluate_all(
            "els => els.map(el => el.dataset.char)"
        )
        assert "\u0372" in found, found[:10]
        await search.fill("")
        await page.wait_for_timeout(350)

        # The Greek filter also starts with standard Greek letters.
        await page.locator('[data-filter="Greek"]').click()
        await page.wait_for_timeout(250)
        greek = await page.locator(".symbol-btn").evaluate_all(
            "els => els.map(el => el.dataset.char)"
        )
        assert greek and greek[0] in ("π", "α"), greek[:5]
        for ch in ["\u0370", "\u0371", "\u0372"]:
            assert ch not in greek[:40], ch
        await page.locator('[data-filter="All"]').click()
        await page.wait_for_timeout(200)

        # The theme button has a visible label and updates its accessible name.
        theme = page.locator("#btn-theme")
        assert "Theme" in await theme.inner_text()
        assert await theme.get_attribute("aria-label") == "Switch to dark theme"
        before = await page.evaluate("document.documentElement.dataset.theme")
        await theme.click()
        await page.wait_for_timeout(200)
        after = await page.evaluate("document.documentElement.dataset.theme")
        assert after != before, (before, after)
        expected = "Switch to light theme" if after == "dark" else "Switch to dark theme"
        assert await theme.get_attribute("aria-label") == expected
        await theme.click()
        await page.wait_for_timeout(200)

        # Maxwell's equations entry previews, contains all four laws and inserts.
        await page.locator('[data-panel="library"]').click()
        await page.wait_for_timeout(300)
        await page.locator("#library-search").fill("Maxwell's equations")
        await page.wait_for_timeout(400)
        item = page.locator(".library-item", has_text="Maxwell's equations (differential)")
        assert await item.count() == 1
        assert await item.locator(".lib-preview svg").count() == 1
        await item.locator(".lib-insert").click()
        await page.wait_for_timeout(350)
        latex = await page.locator("#latex-input").input_value()
        assert latex.count("\\nabla") == 4, latex
        assert "\\times" in latex and "\\frac{\\partial" in latex, latex
        assert not errors, f"page errors: {errors}"
        await browser.close()


def main() -> int:
    try:
        import playwright  # noqa: F401
    except Exception:
        print("SKIP: playwright not installed")
        return 0
    with running_server(ROOT, label="ui_defaults") as server:
        print(server_summary(server))
        try:
            asyncio.run(run(server.base))
        except Exception as exc:
            text = str(exc)
            if "Executable doesn" in text or "BrowserType.launch" in text:
                print("SKIP: chromium not installed for Playwright:", exc)
                return 0
            raise
    print("UI default checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
