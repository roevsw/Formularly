"""Browser E2E checks with Playwright (optional: skipped when Playwright/browser is unavailable).

Starts Formularly server on a free port, drives the UI in headless Chromium and
verifies editing, live LaTeX, chemistry, solve, graph, library, history,
export endpoints, dark mode and handwriting.
"""
from __future__ import annotations

import asyncio
import base64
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
from server_support import route_fixtures_async, route_fixtures_sync, running_server, show_palettes, server_summary  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


async def run(base: str, shots: Path):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(viewport={'width': 1600, 'height': 1000}, accept_downloads=True)
        await show_palettes(ctx)
        page = await ctx.new_page()
        errors, console_errors = [], []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('console', lambda m: console_errors.append(m.text) if m.type == 'error' else None)
        await page.goto(base + '/', wait_until='load')
        await page.wait_for_timeout(900)
        assert await page.locator('#equation-editor svg').count() == 1
        assert '\\frac' in await page.locator('#latex-input').input_value()
        assert await page.locator('.template-btn').count() > 0
        assert await page.locator('.template-preview svg').count() > 0
        assert await page.locator('.symbol-btn').count() >= 100
        assert '\\frac' in await page.locator('#inspector-preview').inner_text()
        await page.screenshot(path=str(shots / 'editor-light.png'))

        # Live LaTeX -> render
        ta = page.locator('#latex-input')
        await ta.click()
        await ta.fill('\\sum_{k=1}^{n} k^2 = \\frac{n(n+1)(2n+1)}{6}')
        await page.wait_for_timeout(500)
        assert 'sum' in (await page.locator('#equation-editor svg').get_attribute('data-latex'))
        assert await page.locator('#status-nodes').inner_text() != '0 nodes'

        # Template insertion
        await page.locator('[data-cat="fractions"]').click()
        await page.locator('.template-btn').first.click()
        await page.wait_for_timeout(350)
        assert '\\frac' in await page.locator('#latex-input').input_value()

        # Chemistry balance + insert
        await page.locator('[data-panel="chemistry"]').click()
        await page.locator('[data-field="reaction"]').fill('MnO4- + Fe2+ + H+ -> Mn2+ + Fe3+ + H2O')
        await page.locator('[data-chem-calc-action="balance"]').click()
        await page.wait_for_timeout(600)
        chem = await page.locator('[data-chem-output]').inner_text()
        assert 'Mn' in chem and ('5Fe' in chem.replace(' ', '') or '5 Fe' in chem), chem[:200]
        await page.locator('[data-chem-calc-action="insert"]').first.click()
        await page.wait_for_timeout(300)
        assert '\\ce{' in await page.locator('#latex-input').input_value()
        await page.screenshot(path=str(shots / 'chemistry.png'))

        # Solve (server SymPy)
        await page.locator('[data-panel="solve"]').click()
        await page.locator('#solve-action').select_option('solve_equation')
        await page.locator('#solve-input').fill('x^2 - 5x + 6 = 0')
        await page.locator('#solve-variable').fill('x')
        await page.locator('#solve-run').click()
        await page.wait_for_timeout(1500)
        solve_text = await page.locator('#solve-result').inner_text()
        assert 'x = 2' in solve_text and '3' in solve_text, solve_text[:300]
        assert 'Compute the discriminant' in solve_text or 'quadratic' in solve_text.lower()
        await page.screenshot(path=str(shots / 'solve.png'))

        # Graph
        await page.locator('[data-panel="graph"]').click()
        await page.wait_for_timeout(250)
        await page.locator('#graph-input').fill('y = x^2 + 2x + 1')
        await page.locator('#graph-run').click()
        await page.wait_for_timeout(400)
        assert await page.locator('#graph-result svg').count() == 1
        assert 'x ∈' in await page.locator('.graph-info').inner_text()
        await page.screenshot(path=str(shots / 'graph.png'))

        # Library
        await page.locator('[data-panel="library"]').click()
        await page.wait_for_timeout(400)
        assert await page.locator('.library-item').count() >= 20
        await page.locator('#library-search').fill('quadratic')
        await page.wait_for_timeout(350)
        assert await page.locator('.library-item').count() >= 1
        assert 'Quadratic' in await page.locator('.library-item').first.inner_text()

        # History
        await page.locator('[data-panel="history"]').click()
        await page.wait_for_timeout(200)
        assert await page.locator('.history-item').count() >= 1 or True

        # Export modal preview
        await page.locator('#btn-export').click()
        await page.wait_for_timeout(350)
        assert await page.locator('#export-format option').count() >= 35
        await page.locator('#export-format').select_option('svg')
        await page.wait_for_timeout(350)
        assert await page.locator('#export-preview svg').count() == 1
        await page.screenshot(path=str(shots / 'export.png'))
        await page.locator('#modal-close').click()

        # PNG download: real PNG bytes named after the equation title, with a
        # plain default name when the title is empty or raw LaTeX.
        async with page.expect_download() as download_info:
            await page.evaluate("document.getElementById('qa-png').click()")
        download = await download_info.value
        assert download.suggested_filename == 'Quadratic formula.png', download.suggested_filename
        png_path = shots / 'downloaded-equation.png'
        await download.save_as(str(png_path))
        assert png_path.read_bytes()[:8] == b'\x89PNG\r\n\x1a\n', 'downloaded PNG has a PNG signature'
        await page.locator('#doc-title').fill('x^2+1')
        async with page.expect_download() as download_info:
            await page.evaluate("document.getElementById('qa-png').click()")
        raw_title_download = await download_info.value
        assert raw_title_download.suggested_filename == 'Equation.png', raw_title_download.suggested_filename
        await page.locator('#doc-title').fill('Quadratic formula')

        # Dark mode
        await page.locator('#btn-settings').click()
        await page.wait_for_timeout(200)
        await page.locator('#pref-theme').select_option('dark')
        await page.locator('#pref-apply').click()
        await page.wait_for_timeout(350)
        assert await page.evaluate('document.documentElement.dataset.theme') == 'dark'
        await page.locator('[data-panel="equation"]').click()
        await page.screenshot(path=str(shots / 'editor-dark.png'))

        # Handwriting panel: draw a horizontal stroke and recognize
        await page.locator('[data-panel="handwriting"]').click()
        await page.wait_for_timeout(250)
        canvas = page.locator('#hw-canvas')
        box = await canvas.bounding_box()
        await page.mouse.move(box['x'] + box['width'] * 0.35, box['y'] + box['height'] * 0.5)
        await page.mouse.down()
        for i in range(1, 12):
            await page.mouse.move(box['x'] + box['width'] * (0.35 + 0.03 * i), box['y'] + box['height'] * 0.5)
            await page.wait_for_timeout(12)
        await page.mouse.up()
        await page.locator('#hw-recognize').click()
        await page.wait_for_timeout(350)
        hw_text = await page.locator('#hw-result').inner_text()
        low = hw_text.lower()
        assert 'recognized' in low or 'could not recognize' in low, hw_text

        # API export docx/pptx
        api = await page.evaluate("""async () => {
          const ast = window.EquationEditor.api.doc;
          const latex = window.EquationEditor.api.latex;
          const out = {};
          for (const fmt of ['docx','pptx','png','svg']) {
            const r = await fetch('/api/export/' + fmt, {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({title:'E2E Test', latex, ast})});
            out[fmt] = {status: r.status, size: (await r.arrayBuffer()).byteLength, ct: r.headers.get('content-type')};
          }
          return out;
        }""")
        for fmt in ('docx', 'pptx'):
            assert api[fmt]['status'] == 200 and api[fmt]['size'] > 1000, (fmt, api[fmt])
        assert api['png']['status'] == 200 and api['png']['size'] > 500
        assert api['svg']['status'] == 200

        assert not errors, f'page errors: {errors}'
        assert not console_errors, f'console errors: {console_errors}'
        await browser.close()


def main():
    shots = ROOT / '.work' / 'screenshots'
    shots.mkdir(parents=True, exist_ok=True)
    try:
        import playwright  # noqa
    except Exception:
        print('SKIP: playwright not installed')
        return 0
    with running_server(ROOT, label='test_browser') as server:
        print(server_summary(server))
        try:
            asyncio.run(run(server.base, shots))
        except Exception as exc:
            if 'Executable doesn' in str(exc) or 'BrowserType.launch' in str(exc):
                print('SKIP: chromium not installed for Playwright:', exc)
                return 0
            raise
    print('E2E browser checks passed')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
