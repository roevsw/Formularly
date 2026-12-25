"""Browser checks for focus windows: every tool in its own resizable window.

Starts the Formularly server on a free port and drives the application in
headless Chromium.  For each of the nine tools the check opens the focus window
through its detach control, verifies that only that tool is visible and usable,
resizes the window through three sizes and watches for horizontal overflow.
It also covers the Theme and High contrast buttons of a focus window: they
inherit the main window's appearance, follow later changes made there and
override it for that window alone without touching the saved preference.

Playwright and its Chromium build are optional; the script exits with status 0
and a SKIP line when they are not installed.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

_E2E_DIR = Path(__file__).resolve().parent
if str(_E2E_DIR) not in sys.path:
    sys.path.insert(0, str(_E2E_DIR))
from server_support import running_server, server_summary  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

TOOLS = ['equation', 'calculator', 'chemistry', 'solve', 'graph', 'handwriting', 'library', 'periodic', 'history']
SIZES = [(480, 640), (900, 700), (1400, 900)]

TOOL_CONTROL = {
    'equation': '#equation-editor svg',
    'calculator': '.ckp-key[data-key="digit2"]',
    'chemistry': '[data-chem-calc-action="balance"]',
    'solve': '#solve-run',
    'graph': '#graph-input',
    'handwriting': '#hw-canvas',
    'library': '#library-search',
    'periodic': '.ep-el',
    'history': '#history-search',
}

OVERFLOW_SCRIPT = """
() => {
  const vw = window.innerWidth;
  const offenders = [];
  for (const el of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) continue;
    if (r.right > vw + 1 || r.left < -1) {
      let p = el.parentElement;
      let inScroller = false;
      while (p && p !== document.body) {
        const s = getComputedStyle(p);
        if ((s.overflowX === 'auto' || s.overflowX === 'scroll') && p.scrollWidth > p.clientWidth + 1) {
          inScroller = true;
          break;
        }
        p = p.parentElement;
      }
      if (!inScroller) offenders.push((el.id || el.className || el.tagName) + ':' + Math.round(r.left) + '..' + Math.round(r.right));
    }
  }
  return {
    scrollWidth: document.documentElement.scrollWidth,
    clientWidth: document.documentElement.clientWidth,
    bodyScrollWidth: document.body.scrollWidth,
    offenders: offenders.slice(0, 8),
  };
}
"""

VISIBILITY_SCRIPT = """
() => {
  const visible = (selector) => {
    const el = document.querySelector(selector);
    if (!el) return false;
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 0 && r.height > 0;
  };
  const panels = [...document.querySelectorAll('.panel-content')].map((panel) => ({
    id: panel.dataset.panelContent,
    visible: visible('[data-panel-content="' + panel.dataset.panelContent + '"]'),
  }));
  return {
    focusTool: document.documentElement.dataset.focusTool || null,
    focusWindow: document.documentElement.dataset.focusWindow || null,
    theme: document.documentElement.dataset.theme || null,
    contrast: document.documentElement.dataset.contrast || '',
    title: document.title,
    topbar: visible('.topbar'),
    statusbar: visible('.statusbar'),
    inspector: visible('.inspector-panel'),
    palette: visible('.palette-panel'),
    focusBar: visible('#focus-bar'),
    themeButton: visible('#focus-theme-btn'),
    contrastButton: visible('#focus-contrast-btn'),
    editorCard: visible('.editor-card'),
    contextPanel: visible('#context-panel'),
    panels,
  };
}
"""


async def select_tool_tab(page, tool):
    """Pick a workspace mode the way the strip offers it (tab or More menu)."""
    tab = page.locator(f'.mode-tab[data-panel="{tool}"]')
    more = page.locator('#mode-tabs-more')
    if await more.is_visible():
        box = await tab.bounding_box()
        nav = await page.locator('.mode-tabs').bounding_box()
        inside = bool(box and nav and box['x'] >= nav['x'] - 1 and box['x'] + box['width'] <= nav['x'] + nav['width'] + 1)
        if not inside:
            await more.click()
            await page.locator(f'.mode-tabs-menu-item[data-mode-panel="{tool}"]').click()
            await page.wait_for_timeout(150)
            return
    await tab.click()
    await page.wait_for_timeout(120)


async def open_focus(context, page, tool):
    if tool != 'equation':
        await select_tool_tab(page, tool)
    detach = page.locator(f'[data-detach-tool="{tool}"]').first
    assert await detach.is_visible(), f'detach control for {tool} is visible'
    async with context.expect_page() as info:
        await detach.click()
    popup = await info.value
    errors = []
    popup.on('pageerror', lambda exc: errors.append(str(exc)))
    popup.on('console', lambda msg: errors.append('console: ' + msg.text)
             if msg.type == 'error' and 'Failed to load resource' not in msg.text else None)
    await popup.wait_for_load_state('load')
    await popup.wait_for_function("document.documentElement.classList.contains('focus-window')")
    await popup.wait_for_timeout(250)
    return popup, errors


async def exercise_tool(popup, tool):
    if tool == 'equation':
        assert await popup.locator('.editor-toolbar').is_visible()
        assert await popup.locator('#equation-editor svg').count() == 1
        await popup.locator('#latex-input').fill('x^2 + 1')
        await popup.wait_for_function("document.querySelector('#equation-editor svg')?.getAttribute('data-latex')?.includes('x^{2}')")
        latex = await popup.locator('#equation-editor svg').first.get_attribute('data-latex')
        assert 'x^{2}' in latex, latex
        await popup.locator('#classic-toolbar .classic-toolbar > .mt-smallbar [data-mt-role="small"][title="Fraction"]').click()
        await popup.wait_for_function("document.querySelector('#latex-input').value.includes('\\\\frac')")
    elif tool == 'calculator':
        await popup.locator('.calc-natural-entry-display').click()
        for key in ['digit2', 'add', 'digit3', 'multiply', 'digit4']:
            await popup.locator(f'.ckp-key[data-key="{key}"]').click()
        assert await popup.locator('#calc-entry').input_value() == '2+3×4'
        await popup.locator('.ckp-key[data-key="evaluate"]').click()
        await popup.wait_for_function("document.querySelector('[data-calc-result-main]').textContent === '14'")
        assert await popup.locator('.calc-history-item').count() >= 1
    elif tool == 'chemistry':
        await popup.locator('[data-field="reaction"]').fill('H2 + O2 -> H2O')
        await popup.locator('[data-chem-calc-action="balance"]').click()
        await popup.wait_for_function(
            "() => /balanced|H₂O/i.test(document.querySelector('[data-chem-output]')?.textContent || '')",
            timeout=30000,
        )
        text = await popup.locator('[data-chem-output]').inner_text()
        assert 'balanced' in text.lower() or 'H₂O' in text, text[:160]
    elif tool == 'solve':
        await popup.locator('#solve-input').fill('x^2 - 5x + 6 = 0')
        await popup.locator('#solve-action').select_option('solve_equation')
        await popup.locator('#solve-run').click()
        await popup.wait_for_function(
            "() => { const t = document.querySelector('#solve-result')?.textContent || ''; return t.includes('x = 2') && t.includes('3'); }",
            timeout=25000,
        )
        text = await popup.locator('#solve-result').inner_text()
        assert '2' in text and '3' in text, text[:200]
    elif tool == 'graph':
        await popup.locator('#graph-input').fill('y = x^2 + 2x + 1')
        await popup.locator('#graph-run').click()
        await popup.wait_for_function("document.querySelectorAll('#graph-result svg').length === 1")
    elif tool == 'handwriting':
        canvas = popup.locator('#hw-canvas')
        box = await canvas.bounding_box()
        assert box and box['width'] > 40 and box['height'] > 20, box
        await popup.mouse.move(box['x'] + box['width'] * 0.3, box['y'] + box['height'] * 0.5)
        await popup.mouse.down()
        for i in range(1, 12):
            await popup.mouse.move(box['x'] + box['width'] * (0.3 + 0.03 * i), box['y'] + box['height'] * 0.5)
            await popup.wait_for_timeout(10)
        await popup.mouse.up()
        await popup.locator('#hw-recognize').click()
        await popup.wait_for_timeout(350)
        text = await popup.locator('#hw-result').inner_text()
        assert 'recognized' in text.lower() or 'could not recognize' in text.lower(), text
    elif tool == 'library':
        await popup.wait_for_function("document.querySelectorAll('.library-item').length >= 10")
        await popup.locator('#library-search').fill('quadratic')
        await popup.wait_for_function("document.querySelectorAll('.library-item').length >= 1 && /Quadratic/i.test(document.querySelector('.library-item')?.textContent || '')")
        assert 'Quadratic' in await popup.locator('.library-item').first.inner_text()
    elif tool == 'periodic':
        await popup.wait_for_function("document.querySelectorAll('.ep-el').length >= 100")
        await popup.locator('.ep-el').first.click()
        await popup.wait_for_timeout(200)
        await popup.locator('.ep-search-input').fill('oxygen')
        await popup.wait_for_function("document.querySelectorAll('.ep-el').length >= 1")
    elif tool == 'history':
        await popup.evaluate(
            "localStorage.setItem('eqe.history', JSON.stringify([{id:'h1', title:'Quadratic', latex:'x^2', time: Date.now()}]))"
        )
        await popup.reload(wait_until='load')
        await popup.wait_for_function("document.querySelectorAll('.history-item').length >= 1")
        await popup.locator('#history-search').fill('quadratic')
        await popup.wait_for_timeout(300)
        assert await popup.locator('.history-item').count() == 1


async def check_sizes(popup, tool, shots):
    for width, height in SIZES:
        await popup.set_viewport_size({'width': width, 'height': height})
        await popup.wait_for_timeout(220)
        state = await popup.evaluate(VISIBILITY_SCRIPT)
        assert state['focusBar'] and state['themeButton'] and state['contrastButton'], (tool, width, state)
        overflow = await popup.evaluate(OVERFLOW_SCRIPT)
        assert overflow['scrollWidth'] <= overflow['clientWidth'] + 1, (tool, width, overflow)
        assert overflow['bodyScrollWidth'] <= overflow['clientWidth'] + 1, (tool, width, overflow)
        assert not overflow['offenders'], (tool, width, overflow['offenders'])
        assert await popup.locator(TOOL_CONTROL[tool]).first.is_visible(), (tool, width, TOOL_CONTROL[tool])
        if tool != 'equation':
            assert await popup.locator(f'[data-panel-content="{tool}"]').is_visible(), (tool, width)
        if width == 900 and height == 700:
            await popup.screenshot(path=str(shots / f'focus-{tool}-light.png'))
    await popup.set_viewport_size({'width': 900, 'height': 700})
    await popup.wait_for_timeout(150)


async def run(base: str, shots: Path):
    from playwright.async_api import async_playwright
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={'width': 1600, 'height': 1000})
        context.set_default_timeout(20000)
        page = await context.new_page()
        errors = []
        page.on('pageerror', lambda exc: errors.append('page: ' + str(exc)))
        page.on('console', lambda msg: errors.append('console: ' + msg.text)
                if msg.type == 'error' and 'Failed to load resource' not in msg.text else None)
        await page.goto(base + '/', wait_until='load')
        await page.wait_for_function("document.querySelectorAll('[data-detach-tool]').length === 9", timeout=30000)
        await page.wait_for_timeout(200)

        # The full application keeps every tool and its detach control.
        assert await page.locator('.mode-tab').count() == 9
        for tool in TOOLS:
            assert await page.locator(f'[data-detach-tool="{tool}"]').count() == 1, tool
        assert await page.locator('#btn-theme').is_visible()
        assert await page.evaluate("document.documentElement.classList.contains('focus-mode')") is False

        # Record the window.open arguments to check the pop-up call is marked for a desktop shell.
        await page.evaluate("""() => {
          const original = window.open.bind(window);
          window.__focusOpenCalls = [];
          window.open = (url, name, features) => {
            window.__focusOpenCalls.push({ url, name, features });
            return original(url, name, features);
          };
        }""")

        for tool in TOOLS:
            popup, popup_errors = await open_focus(context, page, tool)
            parsed = urlparse(popup.url)
            query = parse_qs(parsed.query)
            assert query.get('focus') == [tool], popup.url
            assert query.get('win') and query['win'][0], popup.url
            state = await popup.evaluate(VISIBILITY_SCRIPT)
            assert state['focusTool'] == tool, state
            assert state['focusWindow'] == query['win'][0], state
            assert state['focusBar'] and state['themeButton'] and state['contrastButton'], state
            assert await popup.locator('#focus-theme-btn').get_attribute('aria-label') == 'Theme'
            assert await popup.locator('#focus-contrast-btn').get_attribute('aria-label') == 'High contrast'
            assert not state['topbar'] and not state['statusbar'] and not state['inspector'], state
            assert state['title'].startswith('Equation editor') or state['title'].startswith({
                'calculator': 'Calculator', 'chemistry': 'Chemistry', 'solve': 'Solve & Steps', 'graph': 'Graph',
                'handwriting': 'Handwriting', 'library': 'Library', 'periodic': 'Periodic table', 'history': 'History',
            }[tool]), state['title']
            visible_panels = [p['id'] for p in state['panels'] if p['visible']]
            if tool == 'equation':
                assert state['editorCard'] and not state['palette'], state
                assert not state['contextPanel'], state
                assert all(p['id'] == 'equation' for p in state['panels'] if p['visible']), visible_panels
            else:
                assert not state['palette'] and not state['editorCard'], state
                assert state['contextPanel'], state
                assert visible_panels == [tool], visible_panels
            await exercise_tool(popup, tool)
            await check_sizes(popup, tool, shots)
            assert not popup_errors, f'{tool}: {popup_errors[:3]}'
            await popup.close()

        calls = await page.evaluate('window.__focusOpenCalls')
        assert len(calls) == len(TOOLS), len(calls)
        for call, tool in zip(calls, TOOLS):
            assert call['name'].startswith(f'formularly-focus-{tool}-'), call
            assert call['features'].startswith('formularly-focus,'), call
            assert f'focus={tool}' in call['url'], call
        assert not errors, errors[:3]

        # Theme and high contrast: inherit, follow the main window, override locally.
        page2 = await context.new_page()
        await page2.goto(base + '/', wait_until='load')
        await page2.wait_for_function("document.querySelectorAll('[data-detach-tool]').length === 9", timeout=30000)
        await page2.wait_for_timeout(150)
        assert await page2.evaluate("document.documentElement.dataset.theme") == 'light'
        assert await page2.evaluate("document.documentElement.dataset.contrast || ''") == ''
        focus_calc, calc_errors = await open_focus(context, page2, 'calculator')
        assert await focus_calc.evaluate("document.documentElement.dataset.theme") == 'light'
        assert await focus_calc.evaluate("document.documentElement.dataset.contrast || ''") == ''
        light_bg = await focus_calc.evaluate("getComputedStyle(document.body).backgroundColor")
        await page2.locator('#btn-theme').click()
        await page2.wait_for_timeout(350)
        assert await page2.evaluate("document.documentElement.dataset.theme") == 'dark'
        await focus_calc.wait_for_function("document.documentElement.dataset.theme === 'dark'")
        dark_bg = await focus_calc.evaluate("getComputedStyle(document.body).backgroundColor")
        assert dark_bg != light_bg, (light_bg, dark_bg)
        await page2.locator('#toggle-contrast').click()
        await page2.wait_for_timeout(350)
        assert await page2.evaluate("document.documentElement.dataset.contrast") == 'high'
        await focus_calc.wait_for_function("document.documentElement.dataset.contrast === 'high'")
        assert await focus_calc.evaluate("getComputedStyle(document.body).backgroundColor") == 'rgb(0, 0, 0)'
        assert await focus_calc.locator('#focus-contrast-btn').get_attribute('aria-pressed') == 'true'
        saved_before = await page2.evaluate("localStorage.getItem('eqe.prefs')")

        focus_graph, graph_errors = await open_focus(context, page2, 'graph')
        assert await focus_graph.evaluate("document.documentElement.dataset.theme") == 'dark'
        assert await focus_graph.evaluate("document.documentElement.dataset.contrast") == 'high'

        # A Theme change in one focus window stays in that window.
        await focus_calc.locator('#focus-theme-btn').click()
        await focus_calc.wait_for_timeout(250)
        assert await focus_calc.evaluate("document.documentElement.dataset.theme") == 'light'
        assert await focus_graph.evaluate("document.documentElement.dataset.theme") == 'dark'
        assert await page2.evaluate("document.documentElement.dataset.theme") == 'dark'
        assert await page2.evaluate("localStorage.getItem('eqe.prefs')") == saved_before
        # A High contrast change in one focus window stays in that window.
        await focus_calc.locator('#focus-contrast-btn').click()
        await focus_calc.wait_for_timeout(250)
        assert await focus_calc.evaluate("document.documentElement.dataset.contrast || ''") == ''
        assert await focus_calc.evaluate("document.documentElement.dataset.contrast || ''") == ''
        assert await focus_graph.evaluate("document.documentElement.dataset.contrast") == 'high'
        assert await page2.evaluate("document.documentElement.dataset.contrast") == 'high'
        assert await page2.evaluate("localStorage.getItem('eqe.prefs')") == saved_before

        # Main window changes still reach a property the focus window has not overridden
        # and leave the overridden property alone.
        await page2.locator('#toggle-contrast').click()
        await page2.wait_for_timeout(300)
        assert await page2.evaluate("document.documentElement.dataset.contrast || ''") == ''
        await focus_graph.wait_for_function("(document.documentElement.dataset.contrast || '') === ''")
        assert await focus_calc.evaluate("document.documentElement.dataset.contrast || ''") == ''
        await focus_calc.locator('#focus-contrast-btn').click()  # local high contrast again
        await focus_calc.wait_for_timeout(200)
        assert await focus_calc.evaluate("document.documentElement.dataset.contrast") == 'high'
        assert await page2.evaluate("document.documentElement.dataset.contrast || ''") == ''
        await page2.locator('#btn-theme').click()
        await page2.wait_for_timeout(300)
        assert await page2.evaluate("document.documentElement.dataset.theme") == 'light'
        await focus_graph.wait_for_function("document.documentElement.dataset.theme === 'light'")
        assert await focus_calc.evaluate("document.documentElement.dataset.theme") == 'light'

        # A new focus window opens with the main window's appearance, not another window's override.
        await page2.locator('#btn-theme').click()
        await page2.wait_for_timeout(300)
        await page2.locator('#toggle-contrast').click()
        await page2.wait_for_timeout(300)
        assert await page2.evaluate("document.documentElement.dataset.theme") == 'dark'
        assert await page2.evaluate("document.documentElement.dataset.contrast") == 'high'
        focus_history, _ = await open_focus(context, page2, 'history')
        assert await focus_history.evaluate("document.documentElement.dataset.theme") == 'dark'
        assert await focus_history.evaluate("document.documentElement.dataset.contrast") == 'high'
        assert await focus_calc.evaluate("document.documentElement.dataset.theme") == 'light'
        assert await focus_calc.evaluate("document.documentElement.dataset.contrast") == 'high'
        assert await focus_graph.evaluate("document.documentElement.dataset.theme") == 'dark'
        assert await focus_graph.evaluate("document.documentElement.dataset.contrast") == 'high'
        assert not calc_errors and not graph_errors, (calc_errors, graph_errors)
        for p in (focus_calc, focus_graph, focus_history):
            await p.close()

        # Optional window id in a direct address, and an unknown tool keeps the full application.
        direct = await context.new_page()
        await direct.set_viewport_size({'width': 900, 'height': 700})
        await direct.goto(base + '/?focus=calculator&win=custom-id', wait_until='load')
        await direct.wait_for_function("document.documentElement.classList.contains('focus-window')")
        await direct.wait_for_timeout(250)
        state = await direct.evaluate(VISIBILITY_SCRIPT)
        assert state['focusTool'] == 'calculator' and state['focusWindow'] == 'custom-id', state
        assert state['focusBar'] and not state['topbar'], state
        await direct.close()

        normal = await context.new_page()
        await normal.goto(base + '/?focus=not-a-tool', wait_until='load')
        await normal.wait_for_function("document.querySelectorAll('[data-detach-tool]').length === 9", timeout=30000)
        await normal.wait_for_timeout(150)
        state = await normal.evaluate(VISIBILITY_SCRIPT)
        assert state['focusTool'] is None and state['topbar'] and state['editorCard'], state
        await normal.close()

        # A desktop bridge intercepts the detach call instead of opening a browser window.
        bridged = await context.new_page()
        await bridged.add_init_script("""
          window.formularlyDesktop = {
            openFocus(url, tool, windowId) {
              window.__bridgeCalls = window.__bridgeCalls || [];
              window.__bridgeCalls.push({ url, tool, windowId });
              return true;
            },
          };
        """)
        await bridged.goto(base + '/', wait_until='load')
        await bridged.wait_for_function("document.querySelectorAll('[data-detach-tool]').length === 9", timeout=30000)
        await bridged.wait_for_timeout(150)
        pages_before = len(context.pages)
        await select_tool_tab(bridged, 'graph')
        await bridged.locator('[data-detach-tool="graph"]').click()
        await bridged.wait_for_timeout(400)
        bridge_calls = await bridged.evaluate('window.__bridgeCalls || []')
        assert len(bridge_calls) == 1, bridge_calls
        assert bridge_calls[0]['tool'] == 'graph', bridge_calls
        assert 'focus=graph' in bridge_calls[0]['url'] and 'win=' in bridge_calls[0]['url'], bridge_calls
        assert len(context.pages) == pages_before, 'bridge call does not open a browser page'
        await bridged.close()

        await browser.close()


def main() -> int:
    shots = ROOT / '.work' / 'screenshots'
    shots.mkdir(parents=True, exist_ok=True)
    try:
        import playwright  # noqa: F401
    except Exception:
        print('SKIP: playwright not installed')
        return 0
    with running_server(ROOT, label='test_focus_windows') as server:
        print(server_summary(server))
        try:
            asyncio.run(run(server.base, shots))
        except Exception as exc:
            if 'Executable doesn' in str(exc) or 'BrowserType.launch' in str(exc):
                print('SKIP: chromium not installed for Playwright:', exc)
                return 0
            raise
    print('Focus window browser checks passed')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
