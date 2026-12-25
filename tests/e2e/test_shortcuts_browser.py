"""Browser checks for editable keyboard shortcuts (optional: skipped without Playwright).

Starts the local server, opens the app in headless Chromium and verifies the
Shortcuts dialog, key capture, conflict reporting, persistence across reloads,
the Preferences entry point and dispatch after remapping.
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
from server_support import route_fixtures_async, route_fixtures_sync, running_server, server_summary  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def free_port():
    s = socket.socket(); s.bind(('127.0.0.1', 0)); p = s.getsockname()[1]; s.close(); return p


async def run(base: str):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(viewport={'width': 1440, 'height': 960})
        page = await ctx.new_page()
        errors, console_errors = [], []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('console', lambda m: console_errors.append(m.text) if m.type == 'error' else None)
        ole_pending_404 = []
        page.on('response', lambda r: ole_pending_404.append(r.url) if r.status == 404 else None)
        await page.goto(base + '/', wait_until='load')
        await page.wait_for_timeout(700)
        assert await page.locator('#equation-editor svg').count() == 1

        # The runtime publishes the shortcut registry and preferences store.
        summary = await page.evaluate("""() => {
          const s = window.EquationEditor.api.shortcuts;
          return {
            commands: s.registry.list().length,
            overrides: s.store.overrides(),
            hasFraction: s.registry.has('editor.fraction'),
          };
        }""")
        assert summary['commands'] >= 16, summary
        assert summary['hasFraction'], summary
        assert summary['overrides'] == {}, summary

        # Shortcuts dialog lists every command with Change and Reset buttons.
        await page.locator('#btn-shortcuts').click()
        await page.wait_for_selector('[data-shortcut-list]')
        assert await page.locator('#modal-title').inner_text() == 'Keyboard shortcuts'
        assert await page.locator('[data-shortcut-id]').count() >= 16
        fraction_row = page.locator('[data-shortcut-id="editor.fraction"]')
        assert 'Insert fraction' in await fraction_row.inner_text()
        assert await fraction_row.locator('[data-shortcut-action="reset"]').is_disabled()

        # Capture a new binding for Insert fraction.
        await fraction_row.locator('[data-shortcut-action="change"]').click()
        await page.wait_for_timeout(100)
        status = page.locator('[data-shortcut-status]')
        assert 'Press the new shortcut' in await status.inner_text()
        await page.keyboard.press('Control+Shift+K')
        await page.wait_for_timeout(150)
        assert 'Shortcut updated' in await status.inner_text()
        assert await page.locator('[data-shortcut-id="editor.fraction"]').get_attribute('data-custom') == 'true'
        row_text = await page.locator('[data-shortcut-id="editor.fraction"]').inner_text()
        assert 'Shift' in row_text and 'K' in row_text, row_text
        stored = await page.evaluate("localStorage.getItem('eqe.shortcuts')")
        assert 'Mod+Shift+K' in stored, stored
        assert await page.evaluate("window.EquationEditor.api.shortcuts.store.overrides()['editor.fraction']") == 'Mod+Shift+K'

        # Conflicting combination is refused with the command that owns it.
        open_row = page.locator('[data-shortcut-id="app.open"]')
        await open_row.locator('[data-shortcut-action="change"]').click()
        await page.keyboard.press('Control+S')
        await page.wait_for_timeout(120)
        conflict_text = await status.inner_text()
        assert 'Save equation' in conflict_text, conflict_text
        assert 'Press the new shortcut' not in conflict_text
        assert await page.evaluate("window.EquationEditor.api.shortcuts.store.overrides()['app.open']") is None
        await page.keyboard.press('Escape')
        await page.wait_for_timeout(120)
        assert 'cancelled' in (await status.inner_text()).lower()
        assert await page.locator('#modal-backdrop').is_visible()

        # Close the dialog and check dispatch: the new binding works, the old one does not.
        await page.locator('#modal-footer [data-close-modal]').click()
        await page.wait_for_timeout(150)
        await page.locator('#equation-editor').click()
        await page.wait_for_timeout(100)
        # Unchanged defaults still reach their commands.
        await page.keyboard.press('Control+Shift+E')
        await page.wait_for_timeout(100)
        assert await page.evaluate('document.activeElement.id') == 'latex-input'
        await page.locator('#equation-editor').click()
        await page.wait_for_timeout(100)
        # Toolbar hints still name the bindings of the buttons that carry one.
        assert 'Ctrl+B' in (await page.locator('#btn-bold').get_attribute('title'))
        assert 'Control+B' in (await page.locator('#btn-bold').get_attribute('aria-keyshortcuts'))
        before = await page.locator('#latex-input').input_value()
        await page.keyboard.press('Control+F')
        await page.wait_for_timeout(150)
        after_old = await page.locator('#latex-input').input_value()
        assert after_old == before, 'old binding still triggers the command'
        await page.keyboard.press('Control+Shift+K')
        await page.wait_for_timeout(200)
        after_new = await page.locator('#latex-input').input_value()
        assert '\\frac' in after_new, after_new

        # Reload: the saved binding is migrated/applied again.
        await page.reload(wait_until='load')
        await page.wait_for_timeout(700)
        assert await page.evaluate("window.EquationEditor.api.shortcuts.store.overrides()['editor.fraction']") == 'Mod+Shift+K'
        await page.locator('#equation-editor').click()
        await page.keyboard.press('Control+Shift+K')
        await page.wait_for_timeout(200)
        assert '\\frac' in await page.locator('#latex-input').input_value()

        # Preferences dialog opens the same editor.
        await page.locator('#btn-settings').click()
        await page.wait_for_selector('#pref-shortcuts')
        await page.locator('#pref-shortcuts').click()
        await page.wait_for_selector('[data-shortcut-list]')
        assert await page.locator('#modal-title').inner_text() == 'Keyboard shortcuts'

        # Reset one command, then restore all defaults.
        await page.locator('[data-shortcut-id="editor.fraction"] [data-shortcut-action="reset"]').click()
        await page.wait_for_timeout(120)
        assert await page.evaluate("window.EquationEditor.api.shortcuts.store.overrides()") == {}
        await page.locator('[data-shortcut-id="app.save"] [data-shortcut-action="change"]').click()
        await page.keyboard.press('Control+Alt+W')
        await page.wait_for_timeout(120)
        assert await page.evaluate("window.EquationEditor.api.shortcuts.store.overrides()['app.save']") == 'Mod+Alt+W'
        await page.locator('[data-shortcut-action="reset-all"]').click()
        await page.wait_for_timeout(120)
        assert await page.evaluate("window.EquationEditor.api.shortcuts.store.overrides()") == {}
        assert 'restored' in (await page.locator('[data-shortcut-status]').inner_text()).lower()
        await page.locator('#modal-footer [data-close-modal]').click()
        await page.wait_for_timeout(120)

        # Programmatic remap through the public API and local cleanup.
        result = await page.evaluate("window.EquationEditor.api.shortcuts.remap('editor.root', 'Mod+Shift+W')")
        assert result['ok'] is True
        assert await page.evaluate("window.EquationEditor.api.shortcuts.resetAll().ok") is True
        assert await page.evaluate("window.EquationEditor.api.shortcuts.store.overrides()") == {}

        assert not errors, f'page errors: {errors}'
        if ole_pending_404 and all(url.endswith('/api/ole/pending') for url in ole_pending_404):
            console_errors = [e for e in console_errors if 'Failed to load resource' not in e]
        assert not console_errors, f'console errors: {console_errors}'
        await browser.close()


def main():
    try:
        import playwright  # noqa
    except Exception:
        print('SKIP: playwright not installed')
        return 0
    with running_server(ROOT, label='shortcuts_browser') as server:
        print(server_summary(server))
        try:
            asyncio.run(run(server.base))
        except Exception as exc:
            if 'Executable doesn' in str(exc) or 'BrowserType.launch' in str(exc):
                print('SKIP: chromium not installed for Playwright:', exc)
                return 0
            raise
    print('Shortcut browser checks passed')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
