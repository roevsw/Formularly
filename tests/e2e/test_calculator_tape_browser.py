"""Browser checks for the calculator result card and history tape.

Serves the repository over HTTP and drives tests/fixtures/calculator-tape-demo.html
in headless Chromium through Playwright. Covers formatting controls, exact and
decimal display, angle modes, typeset results, history actions, Ans chips,
clipboard copy, editor insertion payloads (fractions, equations, chemistry,
matrices), error reporting, keyboard operation, localStorage persistence and
recovery, light/dark/high-contrast contrast ratios and narrow layouts.

Skips cleanly when Playwright or its Chromium build is unavailable.
"""
from __future__ import annotations

import sys
import asyncio
import functools
import http.server
import json
import threading
from pathlib import Path

_E2E_DIR = Path(__file__).resolve().parent
if str(_E2E_DIR) not in sys.path:
    sys.path.insert(0, str(_E2E_DIR))
from server_support import route_fixtures_async, route_fixtures_sync, running_server, server_summary  # noqa: E402

ROOT_MARKERS = ('app/js/core/ast.js', 'app/index.html')


def find_repo_root(start: Path) -> Path:
    for parent in [start, *start.parents]:
        if all((parent / marker).exists() for marker in ROOT_MARKERS):
            return parent
    return start.parents[2]


ROOT = find_repo_root(Path(__file__).resolve())
FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures' / 'calculator-tape-demo.html'
REL_FIXTURE = FIXTURE.relative_to(ROOT).as_posix()


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):  # noqa: D401 - silence request logging
        pass


def start_server():
    handler = functools.partial(QuietHandler, directory=str(ROOT))
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


CONTRAST_JS = r"""
() => {
  function parseColor(str) {
    str = String(str || '').trim();
    let m = /^rgba?\(([^)]+)\)$/.exec(str);
    if (m) {
      const parts = m[1].split(/[\s,\/]+/).filter(Boolean).map(Number);
      return [parts[0], parts[1], parts[2], parts.length > 3 ? parts[3] : 1];
    }
    m = /^color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+))?\)$/.exec(str);
    if (m) return [Number(m[1]) * 255, Number(m[2]) * 255, Number(m[3]) * 255, m[4] == null ? 1 : Number(m[4])];
    if (str === 'transparent') return [0, 0, 0, 0];
    return null;
  }
  function blend(fg, bg) {
    const a = fg[3];
    return [fg[0] * a + bg[0] * (1 - a), fg[1] * a + bg[1] * (1 - a), fg[2] * a + bg[2] * (1 - a)];
  }
  function effectiveBg(el) {
    const layers = [];
    let node = el;
    while (node && node.nodeType === 1) {
      const c = parseColor(getComputedStyle(node).backgroundColor);
      if (c && c[3] > 0) {
        layers.push(c);
        if (c[3] >= 0.999) break;
      }
      node = node.parentElement;
    }
    let base = [255, 255, 255];
    for (let i = layers.length - 1; i >= 0; i--) base = blend(layers[i], base);
    return base;
  }
  function effectiveFg(el) {
    const c = parseColor(getComputedStyle(el).color);
    const bg = effectiveBg(el);
    return c ? blend(c, bg) : [0, 0, 0];
  }
  function luminance(rgb) {
    const lin = rgb.map(v => {
      const c = v / 255;
      return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
  }
  function contrast(el) {
    const fg = effectiveFg(el);
    const bg = effectiveBg(el);
    const l1 = luminance(fg), l2 = luminance(bg);
    const ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
    return Math.round(ratio * 100) / 100;
  }
  const checks = [];
  const selectors = [
    ['.calc-tape-heading h2', 4.5],
    ['.calc-tape-heading p', 4.5],
    ['.calc-tape-pill', 4.5],
    ['.calc-control-label', 4.5],
    ['.calc-segmented button[aria-pressed="false"]', 4.5],
    ['.calc-segmented button[aria-pressed="true"]', 4.5],
    ['.calc-control-angle .calc-segmented button[aria-pressed="true"]', 4.5],
    ['.calc-control-angle .calc-segmented button[aria-pressed="false"]', 4.5],
    ['.calc-answers .calc-control-label', 4.5],
    ['.calc-ans-chip', 4.5],
    ['.calc-ans-chip-current', 4.5],
    ['.calc-badge', 4.5],
    ['.calc-chip', 4.5],
    ['.calc-expression code', 4.5],
    ['.calc-secondary code', 4.5],
    ['.calc-secondary .calc-field-label', 4.5],
    ['.calc-btn', 4.5],
    ['.calc-btn-primary', 4.5],
    ['.calc-history-head h3', 4.5],
    ['.calc-history-expr', 4.5],
    ['.calc-history-result', 4.5],
    ['.calc-history-time', 4.5],
    ['.calc-history-meta .calc-chip', 4.5],
    ['.calc-history-actions .calc-mini', 4.5],
    ['.calc-history-empty strong', 4.5],
    ['.calc-badge-error', 4.5],
    ['.calc-error-msg', 4.5],
    ['.calc-error-code', 4.5],
    ['.calc-result-error .calc-btn', 4.5],
    ['.calc-result-error .calc-btn-primary', 4.5],
  ];
  for (const [sel, need] of selectors) {
    const el = document.querySelector(sel);
    if (!el) continue;
    const style = getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') continue;
    const rect = el.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) continue;
    checks.push({ sel, ratio: contrast(el), need, fg: getComputedStyle(el).color, bg: getComputedStyle(el).backgroundColor });
  }
  return checks;
}
"""


def assert_contrast(checks, theme_name):
    failures = [c for c in checks if c['ratio'] + 0.01 < c['need']]
    assert not failures, f"contrast failures in {theme_name}: {failures}"


async def run(base: str):
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(viewport={'width': 1280, 'height': 940})
        await context.grant_permissions(['clipboard-read', 'clipboard-write'])
        page = await context.new_page()
        errors: list[str] = []
        page.on('pageerror', lambda exc: errors.append(f'pageerror: {exc}'))
        page.on('console', lambda msg: errors.append(f'console: {msg.text}') if msg.type == 'error' else None)
        await route_fixtures_async(page, ROOT)

        await page.goto(f'{base}/{REL_FIXTURE}', wait_until='load')
        await page.wait_for_selector('.calc-tape')
        await page.wait_for_function("() => window.tapeDemo && window.tapeDemo.tape")

        # -- initial state ---------------------------------------------------
        assert await page.locator('.calc-tape').is_visible()
        assert (await page.locator('[data-role="history-count"]').inner_text()).strip() == '0 saved'
        assert await page.locator('[data-action="clear-history"]').is_disabled()
        assert 'No result yet' in await page.locator('[data-role="result"]').inner_text()
        assert 'No previous answers yet' in await page.locator('[data-role="answers"]').inner_text()
        assert 'No calculations yet' in await page.locator('[data-role="history-wrap"]').inner_text()

        # Always-visible angle mode: all three buttons rendered and on screen.
        for mode in ('deg', 'rad', 'grad'):
            btn = page.locator(f'[data-action="set-angle"][data-value="{mode}"]')
            assert await btn.is_visible(), f'angle button {mode} hidden'
            box = await btn.bounding_box()
            assert box and box['width'] > 20 and box['height'] > 15, f'angle button {mode} not laid out'
        assert await page.locator('[data-action="set-angle"][data-value="deg"]').get_attribute('aria-pressed') == 'true'
        assert await page.locator('[data-action="set-exact"][data-value="exact"]').get_attribute('aria-pressed') == 'true'
        assert await page.locator('[data-role="digits"]').input_value() == '10'
        assert await page.locator('[data-role="format"]').input_value() == 'normal'

        # -- result card: exact / decimal ------------------------------------
        await page.evaluate("window.tapeDemo.showSample('fraction')")
        assert await page.locator('.calc-value').get_attribute('data-plain') == '1/2'
        secondary = (await page.locator('.calc-secondary').inner_text()).lower()
        assert 'decimal' in secondary and '0.5' in secondary, secondary
        assert await page.locator('.calc-value .calc-typeset svg').count() == 1
        svg_box = await page.locator('.calc-value .calc-typeset svg').bounding_box()
        assert svg_box and svg_box['width'] > 10 and svg_box['height'] > 10, svg_box
        assert await page.locator('.calc-history-item').count() == 1
        assert '1/3 + 1/6' in await page.locator('.calc-history-item').inner_text()
        assert '1 saved' in await page.locator('[data-role="history-count"]').inner_text()
        assert '1/2' in await page.locator('[data-action="reuse-answer"][data-index="1"]').inner_text()
        assert 'Result 1/2' in await page.locator('[data-role="announcer"]').inner_text()

        await page.locator('[data-action="set-exact"][data-value="decimal"]').click()
        assert await page.locator('[data-action="set-exact"][data-value="decimal"]').get_attribute('aria-pressed') == 'true'
        assert await page.locator('.calc-value').get_attribute('data-plain') == '0.5'
        secondary = (await page.locator('.calc-secondary').inner_text()).lower()
        assert 'exact' in secondary and '1/2' in secondary, secondary
        assert '0.5' in await page.locator('.calc-history-result').inner_text()
        assert await page.locator('.calc-value .calc-typeset svg').count() == 1, 'decimal result still typeset'

        # -- precision and number formats ------------------------------------
        await page.evaluate("window.tapeDemo.showSample('third')")
        assert await page.locator('.calc-value').get_attribute('data-plain') == '0.3333333333'
        digits = page.locator('[data-role="digits"]')
        await digits.fill('5')
        await page.wait_for_function("() => document.querySelector('.calc-value').dataset.plain === '0.33333'")
        await digits.fill('3')
        await page.wait_for_function("() => document.querySelector('.calc-value').dataset.plain === '0.333'")
        await digits.fill('0')
        await digits.press('Tab')
        assert await digits.input_value() == '1', 'digits clamp to 1'
        assert await page.locator('.calc-value').get_attribute('data-plain') == '0.3'
        await digits.fill('10')
        await digits.press('Tab')
        assert await digits.input_value() == '10'

        fmt = page.locator('[data-role="format"]')
        await fmt.select_option('scientific')
        assert await page.locator('.calc-value').get_attribute('data-plain') == '3.333333333e-1'
        await fmt.select_option('engineering')
        assert await page.locator('.calc-value').get_attribute('data-plain') == '333.3333333e-3'
        await fmt.select_option('normal')
        assert await page.locator('.calc-value').get_attribute('data-plain') == '0.3333333333'

        # 0.1 + 0.2 never exposes binary floating-point noise.
        await page.evaluate("window.tapeDemo.showSample('decimal')")
        assert await page.locator('.calc-value').get_attribute('data-plain') == '0.3'
        assert '0.300000' not in await page.locator('.calc-value').get_attribute('data-plain')
        await digits.fill('15')
        await digits.press('Tab')
        assert await page.locator('.calc-value').get_attribute('data-plain') == '0.3'
        await digits.fill('10')
        await digits.press('Tab')

        # -- typeset results for equations, chemistry and matrices -----------
        await page.evaluate("window.tapeDemo.showSample('solve')")
        assert await page.locator('.calc-value').get_attribute('data-plain') == 'x = 2, x = 3'
        assert 'Equation' in await page.locator('.calc-result-card').inner_text()
        assert await page.locator('.calc-value .calc-typeset svg').count() == 1

        await page.evaluate("window.tapeDemo.showSample('chem')")
        assert 'Chemistry' in await page.locator('.calc-result-card').inner_text()
        assert await page.locator('.calc-value .calc-typeset svg').count() == 1

        await page.evaluate("window.tapeDemo.showSample('matrix')")
        assert 'Matrix' in await page.locator('.calc-result-card').inner_text()
        assert await page.locator('.calc-value .calc-typeset svg').count() == 1
        history_count = await page.locator('.calc-history-item').count()
        assert history_count == 6, history_count

        await page.evaluate("window.tapeDemo.tape.setExact(true)")
        await page.evaluate("window.tapeDemo.showSample('sqrt')")
        assert await page.locator('.calc-value').get_attribute('data-plain') == '√2'
        assert '1.414213562' in await page.locator('.calc-secondary').inner_text()
        await page.evaluate("window.tapeDemo.tape.setExact(false)")
        assert await page.locator('.calc-value').get_attribute('data-plain') == '1.414213562'
        await page.evaluate("window.tapeDemo.tape.setExact(true)")

        # -- reuse from history and from Ans chips ---------------------------
        fraction_item = page.locator('.calc-history-item').filter(has_text='1/3 + 1/6').first
        await fraction_item.locator('.calc-history-main').click()
        assert await page.locator('#calc-entry').input_value() == '1/3 + 1/6'
        reused = await page.evaluate("window.tapeDemo.reused")
        assert reused[-1]['text'] == '1/3 + 1/6' and reused[-1]['source'] == 'history', reused[-1]

        ans_text = await page.evaluate("window.tapeDemo.tape.getAns(1).text")
        await page.locator('[data-action="reuse-answer"][data-index="1"]').click()
        assert await page.locator('#calc-entry').input_value() == ans_text
        reused = await page.evaluate("window.tapeDemo.reused")
        assert reused[-1]['source'] == 'answer' and reused[-1]['index'] == 1
        # Ans2 addresses the previous result.
        ans2_text = await page.evaluate("window.tapeDemo.tape.getAns(2).text")
        await page.locator('[data-action="reuse-answer"][data-index="2"]').click()
        assert await page.locator('#calc-entry').input_value() == ans2_text
        assert await page.evaluate("window.tapeDemo.tape.resolveAnsToken('Ans2').text") == ans2_text
        # Reuse result puts the current result into the entry.
        await page.locator('.calc-result-card [data-action="reuse-result"]').click()
        assert await page.locator('#calc-entry').input_value() == await page.locator('.calc-value').get_attribute('data-plain')
        reused = await page.evaluate("window.tapeDemo.reused")
        assert reused[-1]['source'] == 'result', reused[-1]

        # -- copy -------------------------------------------------------------
        await page.evaluate("window.tapeDemo.showSample('fraction')")
        await page.locator('.calc-result-card [data-action="copy-result"]').click()
        copied = await page.evaluate("window.tapeDemo.copied")
        assert copied[-1]['text'] == '1/2' and copied[-1]['label'] == 'Result copied', copied[-1]
        try:
            clip = await page.evaluate("navigator.clipboard.readText()")
            assert clip == '1/2', f'clipboard had {clip!r}'
        except Exception as exc:  # pragma: no cover - depends on headless clipboard support
            print('note: clipboard read unavailable:', exc)
        await page.locator('.calc-result-card [data-action="copy-latex"]').click()
        copied = await page.evaluate("window.tapeDemo.copied")
        assert copied[-1]['text'] == '\\frac{1}{2}' and copied[-1]['label'] == 'LaTeX copied', copied[-1]

        # -- insert into editor: real AST nodes ------------------------------
        async def insert_nodes_after(locator):
            before = await page.evaluate("window.tapeDemo.insertedNodes.length")
            await locator.click()
            await page.wait_for_function(f"() => window.tapeDemo.insertedNodes.length > {before}")
            return await page.evaluate("JSON.stringify(window.tapeDemo.insertedNodes[window.tapeDemo.insertedNodes.length - 1])")

        nodes_json = await insert_nodes_after(page.locator('.calc-result-card [data-action="insert-result"]'))
        assert '"template":"frac"' in nodes_json, nodes_json
        assert await page.evaluate("window.tapeDemo.focused") >= 1
        payloads = await page.evaluate("window.tapeDemo.insertedPayloads")
        assert payloads[-1]['mode'] == 'result' and payloads[-1]['text'] == '1/2'

        nodes_json = await insert_nodes_after(page.locator('.calc-result-card [data-action="insert-equation"]'))
        assert '"template":"frac"' in nodes_json and '"value":"="' in nodes_json, nodes_json
        payloads = await page.evaluate("window.tapeDemo.insertedPayloads")
        assert payloads[-1]['mode'] == 'equation'
        assert payloads[-1]['text'] == '1/3 + 1/6 = 1/2'
        assert payloads[-1]['latex'] == '\\frac{1}{3} + \\frac{1}{6} = \\frac{1}{2}', payloads[-1]['latex']

        nodes_json = await insert_nodes_after(page.locator('.calc-result-card [data-action="insert-expression"]'))
        payloads = await page.evaluate("window.tapeDemo.insertedPayloads")
        assert payloads[-1]['mode'] == 'expression' and payloads[-1]['text'] == '1/3 + 1/6', payloads[-1]
        assert '"template":"frac"' in nodes_json, nodes_json

        await page.evaluate("window.tapeDemo.showSample('chem')")
        nodes_json = await insert_nodes_after(page.locator('.calc-result-card [data-action="insert-result"]'))
        assert 'chem-equation' in nodes_json, nodes_json
        payloads = await page.evaluate("window.tapeDemo.insertedPayloads")
        assert payloads[-1]['mode'] == 'result'
        assert '\\ce{' in payloads[-1]['latex'] and 'CO2' in payloads[-1]['latex'], payloads[-1]['latex']

        await page.evaluate("window.tapeDemo.showSample('matrix')")
        nodes_json = await insert_nodes_after(page.locator('.calc-result-card [data-action="insert-result"]'))
        assert '"type":"matrix"' in nodes_json, nodes_json

        await page.evaluate("window.tapeDemo.showSample('solve')")
        nodes_json = await insert_nodes_after(page.locator('.calc-result-card [data-action="insert-result"]'))
        assert '"x"' in nodes_json, nodes_json

        # Chemistry and solved-equation history entries keep valid equation shapes.
        chem_item = page.locator('.calc-history-item').filter(has_text='CH4').first
        nodes_json = await insert_nodes_after(chem_item.locator('[data-action="insert-entry"]'))
        payloads = await page.evaluate("window.tapeDemo.insertedPayloads")
        assert payloads[-1]['text'] == '\\ce{CH4 + 2O2 -> CO2 + 2H2O}', payloads[-1]
        assert 'chem-equation' in nodes_json, nodes_json

        solve_item = page.locator('.calc-history-item').filter(has_text='x^2 - 5x + 6 = 0').first
        nodes_json = await insert_nodes_after(solve_item.locator('[data-action="insert-entry"]'))
        payloads = await page.evaluate("window.tapeDemo.insertedPayloads")
        assert payloads[-1]['text'] == 'x^2 - 5x + 6 = 0 ⇒ x = 2, x = 3', payloads[-1]
        assert '\\Rightarrow' in payloads[-1]['latex'], payloads[-1]['latex']
        assert len(nodes_json) > 2

        # History entry insert builds "expression = result".
        await page.evaluate("window.tapeDemo.tape.setExact(true)")
        hist = page.locator('.calc-history-item').filter(has_text='1/3 + 1/6').first
        nodes_json = await insert_nodes_after(hist.locator('[data-action="insert-entry"]'))
        payloads = await page.evaluate("window.tapeDemo.insertedPayloads")
        assert payloads[-1]['mode'] == 'equation' and '1/3 + 1/6 = 1/2' == payloads[-1]['text'], payloads[-1]
        assert '"template":"frac"' in nodes_json

        # History copy copies the equation text.
        await hist.locator('[data-action="copy-entry"]').click()
        copied = await page.evaluate("window.tapeDemo.copied")
        assert copied[-1]['text'] == '1/3 + 1/6 = 1/2', copied[-1]

        # -- loose coupling: FormularlyBridge insertion fallback --------------
        await page.evaluate("""() => {
          window.__bridgePayloads = [];
          window.FormularlyBridge = {
            insertPayload(payload) { window.__bridgePayloads.push(payload); return true; },
          };
        }""")
        bridge_result = await page.evaluate("""async () => {
          const { createCalculatorTape } = await import('../../app/js/ui/calculator-tape.js');
          const host = document.createElement('div');
          host.id = 'bridge-tape-test';
          document.body.appendChild(host);
          const tape = createCalculatorTape({ mount: host, storage: null, notify: () => {} });
          tape.showResult({ input: '1/3 + 1/6', exact: '1/2', exactLatex: '\\frac{1}{2}' });
          const ok = await tape.insertCurrent('equation');
          const payload = window.__bridgePayloads[window.__bridgePayloads.length - 1];
          tape.destroy();
          host.remove();
          delete window.FormularlyBridge;
          return { ok, payload, destroyed: host.innerHTML === '' };
        }""")
        assert bridge_result['ok'] is True, bridge_result
        assert bridge_result['payload']['mode'] == 'equation'
        assert bridge_result['payload']['text'] == '1/3 + 1/6 = 1/2', bridge_result['payload']
        assert bridge_result['destroyed'] is True

        # Document-level event fallback when no bridge object is present.
        event_result = await page.evaluate("""async () => {
          const { createCalculatorTape } = await import('../../app/js/ui/calculator-tape.js');
          const host = document.createElement('div');
          document.body.appendChild(host);
          let seen = null;
          const onInsert = event => { seen = event.detail.payload; event.preventDefault(); };
          document.addEventListener('formularly:insert-into-editor', onInsert);
          const tape = createCalculatorTape({ mount: host, storage: null, notify: () => {} });
          tape.showResult({ input: 'x^2', exact: 'x^2', exactLatex: 'x^2' });
          const ok = await tape.insertCurrent('result');
          document.removeEventListener('formularly:insert-into-editor', onInsert);
          tape.destroy();
          host.remove();
          return { ok, seen };
        }""")
        assert event_result['ok'] is True and event_result['seen']['text'] == 'x^2', event_result

        # -- error card -------------------------------------------------------
        count_before_error = await page.locator('.calc-history-item').count()
        await page.evaluate("window.tapeDemo.showError()")
        error_card = page.locator('.calc-result-error')
        assert await error_card.get_attribute('role') == 'alert'
        error_text = await error_card.inner_text()
        assert 'Unexpected operator' in error_text and 'parse_error' in error_text, error_text
        assert await page.locator('.calc-history-item').count() == count_before_error, 'errors are not saved to history'
        assert 'Error: Unexpected operator' in await page.locator('[data-role="announcer"]').inner_text()
        await page.locator('.calc-result-error [data-action="reuse-current"]').click()
        assert await page.locator('#calc-entry').input_value() == '2 + ÷ 3'
        await page.locator('.calc-result-error [data-action="copy-error"]').click()
        copied = await page.evaluate("window.tapeDemo.copied")
        assert 'Unexpected operator' in copied[-1]['text']

        # -- angle mode -------------------------------------------------------
        await page.locator('[data-action="set-angle"][data-value="rad"]').click()
        assert await page.locator('[data-action="set-angle"][data-value="rad"]').get_attribute('aria-pressed') == 'true'
        assert await page.locator('[data-action="set-angle"][data-value="deg"]').get_attribute('aria-pressed') == 'false'
        # Errors keep the input; show a fresh result to see the angle chip follow settings.
        await page.evaluate("window.tapeDemo.showSample('fraction')")
        assert 'RAD' in await page.locator('.calc-result-card .calc-chip-angle').inner_text()
        settings = await page.evaluate("JSON.parse(localStorage.getItem('eqe.calculator.settings'))")
        assert settings['angleMode'] == 'rad', settings

        # -- persistence across reload ---------------------------------------
        await page.locator('[data-action="set-exact"][data-value="decimal"]').click()
        await page.locator('[data-role="digits"]').fill('8')
        await page.locator('[data-role="digits"]').press('Tab')
        await page.locator('[data-role="format"]').select_option('scientific')
        items_before = await page.locator('.calc-history-item').count()
        await page.reload(wait_until='load')
        await page.wait_for_function("() => window.tapeDemo && window.tapeDemo.tape")
        assert await page.locator('[data-action="set-angle"][data-value="rad"]').get_attribute('aria-pressed') == 'true'
        assert await page.locator('[data-action="set-exact"][data-value="decimal"]').get_attribute('aria-pressed') == 'true'
        assert await page.locator('[data-role="digits"]').input_value() == '8'
        assert await page.locator('[data-role="format"]').input_value() == 'scientific'
        assert await page.locator('.calc-history-item').count() == items_before, 'history survives a reload'
        assert '5e-1' == await page.locator('.calc-value').get_attribute('data-plain'), 'last result restored with saved settings'

        # Restore normal defaults for the remaining checks.
        await page.locator('[data-action="set-exact"][data-value="exact"]').click()
        await page.locator('[data-action="set-angle"][data-value="deg"]').click()
        await page.locator('[data-role="format"]').select_option('normal')
        await page.locator('[data-role="digits"]').fill('10')
        await page.locator('[data-role="digits"]').press('Tab')

        # -- keyboard-only operation -----------------------------------------
        await page.locator('[data-action="set-exact"][data-value="decimal"]').focus()
        await page.keyboard.press('Enter')
        assert await page.locator('[data-action="set-exact"][data-value="decimal"]').get_attribute('aria-pressed') == 'true'
        await page.locator('[data-action="set-exact"][data-value="exact"]').focus()
        await page.keyboard.press('Space')
        assert await page.locator('[data-action="set-exact"][data-value="exact"]').get_attribute('aria-pressed') == 'true'

        digits = page.locator('[data-role="digits"]')
        await digits.focus()
        await page.keyboard.press('ArrowUp')
        assert await digits.input_value() == '11'
        await page.keyboard.press('ArrowDown')
        assert await digits.input_value() == '10'

        await page.locator('[data-action="set-angle"][data-value="grad"]').focus()
        await page.keyboard.press('Space')
        assert await page.locator('[data-action="set-angle"][data-value="grad"]').get_attribute('aria-pressed') == 'true'
        await page.locator('[data-action="set-angle"][data-value="deg"]').click()

        # Delete a history entry with the keyboard; focus moves to a neighbour.
        before_delete = await page.locator('.calc-history-item').count()
        first_main = page.locator('.calc-history-main').first
        await first_main.focus()
        await page.keyboard.press('Delete')
        assert await page.locator('.calc-history-item').count() == before_delete - 1
        active_action = await page.evaluate("document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.action : ''")
        assert active_action in ('reuse-entry', 'delete-entry', 'insert-entry', 'copy-entry'), active_action

        # Arrow keys move between history entries without leaving the list.
        mains = page.locator('.calc-history-main')
        if await mains.count() >= 2:
            await mains.first.focus()
            await page.keyboard.press('ArrowDown')
            idx = await page.evaluate("[...document.querySelectorAll('.calc-history-main')].indexOf(document.activeElement)")
            assert idx == 1, idx
            await page.keyboard.press('ArrowUp')
            idx = await page.evaluate("[...document.querySelectorAll('.calc-history-main')].indexOf(document.activeElement)")
            assert idx == 0, idx

        # Every button has a visible text label or an aria-label.
        labels = await page.evaluate("""() => [...document.querySelectorAll('.calc-tape button')].map(b => ({
          text: (b.textContent || '').trim(),
          aria: b.getAttribute('aria-label') || '',
        })).filter(x => !x.text && !x.aria)""")
        assert labels == [], f'unlabelled buttons: {labels}'

        # Focus ring is visible for keyboard users.
        await page.locator('[data-action="set-exact"][data-value="exact"]').focus()
        ring = await page.evaluate("getComputedStyle(document.querySelector('[data-action=set-exact][data-value=exact]')).boxShadow")
        assert ring and ring != 'none', ring

        # -- themes and contrast ----------------------------------------------
        await page.evaluate("window.tapeDemo.showSample('fraction')")
        await page.evaluate("window.tapeDemo.showError()")
        # Keep both a result card and error styles in the DOM: re-show result then inject error styling check separately.
        await page.evaluate("window.tapeDemo.showSample('fraction')")

        for theme, contrast, name in [
            ('light', False, 'light'),
            ('dark', False, 'dark'),
            ('light', True, 'high-contrast light'),
            ('dark', True, 'high-contrast dark'),
        ]:
            await page.evaluate("([t, c]) => { window.tapeDemo.setTheme(t); window.tapeDemo.setContrast(c); }", [theme, contrast])
            await page.evaluate("window.tapeDemo.showSample('fraction')")
            await page.wait_for_timeout(260)
            checks = await page.evaluate(CONTRAST_JS)
            assert len(checks) >= 20, (name, len(checks))
            assert_contrast(checks, name)
            # The error card uses the same theme tokens; check it in every theme too.
            await page.evaluate("window.tapeDemo.showError()")
            await page.wait_for_timeout(260)
            error_checks = await page.evaluate(CONTRAST_JS)
            assert any(c['sel'] == '.calc-error-msg' for c in error_checks), name
            assert_contrast(error_checks, name + ' error card')

        # Error card contrast in dark mode (direct check of the message colour).
        await page.evaluate("window.tapeDemo.setTheme('dark'); window.tapeDemo.setContrast(false); window.tapeDemo.showError();")
        await page.wait_for_timeout(260)
        err_ratio = await page.evaluate("""() => {
          const el = document.querySelector('.calc-error-msg');
          const parse = s => { const m = /^rgba?\\(([^)]+)\\)$/.exec(s.trim()); if (!m) return [0,0,0,1]; const p = m[1].split(/[\\s,\\/]+/).filter(Boolean).map(Number); return [p[0],p[1],p[2],p.length>3?p[3]:1]; };
          const lum = rgb => { const l = rgb.map(v => { const c = v/255; return c <= 0.03928 ? c/12.92 : Math.pow((c+0.055)/1.055, 2.4); }); return 0.2126*l[0]+0.7152*l[1]+0.0722*l[2]; };
          let node = el, bg = [255,255,255], layers = [];
          while (node && node.nodeType === 1) { const c = parse(getComputedStyle(node).backgroundColor); if (c[3] > 0) { layers.push(c); if (c[3] >= 0.999) break; } node = node.parentElement; }
          for (let i = layers.length - 1; i >= 0; i--) { const a = layers[i][3]; bg = [layers[i][0]*a + bg[0]*(1-a), layers[i][1]*a + bg[1]*(1-a), layers[i][2]*a + bg[2]*(1-a)]; }
          const fg0 = parse(getComputedStyle(el).color); const fg = [fg0[0]*fg0[3] + bg[0]*(1-fg0[3]), fg0[1]*fg0[3] + bg[1]*(1-fg0[3]), fg0[2]*fg0[3] + bg[2]*(1-fg0[3])];
          const l1 = lum(fg), l2 = lum(bg); return (Math.max(l1,l2)+0.05)/(Math.min(l1,l2)+0.05);
        }""")
        assert err_ratio >= 4.5, f'dark error contrast {err_ratio}'

        await page.evaluate("window.tapeDemo.setTheme('light'); window.tapeDemo.setContrast(false); window.tapeDemo.showSample('fraction');")

        # -- responsive layout ------------------------------------------------
        await page.set_viewport_size({'width': 480, 'height': 900})
        await page.wait_for_timeout(60)
        overflow = await page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        if overflow > 1:
            culprits = await page.evaluate("""() => {
              const w = window.innerWidth; const out = [];
              for (const el of document.querySelectorAll('*')) {
                const r = el.getBoundingClientRect();
                if (r.right > w + 0.5) out.push(el.tagName + '.' + String(el.className || '').slice(0, 60) + ' right=' + Math.round(r.right));
              }
              return out.slice(0, 10);
            }""")
            raise AssertionError(f'horizontal overflow {overflow}px at 480px: {culprits}')
        for mode in ('deg', 'rad', 'grad'):
            assert await page.locator(f'[data-action="set-angle"][data-value="{mode}"]').is_visible()
        assert await page.locator('.calc-tape').is_visible()
        tape_box = await page.locator('.calc-tape').bounding_box()
        assert tape_box['width'] <= 480, tape_box
        await page.set_viewport_size({'width': 1280, 'height': 940})

        # -- clear, undo and delete ------------------------------------------
        items_before_clear = await page.locator('.calc-history-item').count()
        clear_btn = page.locator('[data-action="clear-history"]')
        await clear_btn.click()
        assert 'Click again' in (await clear_btn.inner_text())
        assert await page.locator('.calc-history-item').count() == items_before_clear
        await clear_btn.click()
        assert await page.locator('.calc-history-item').count() == 0
        assert 'No calculations yet' in await page.locator('[data-role="history-wrap"]').inner_text()
        assert 'History cleared' in await page.locator('[data-role="announcer"]').inner_text()
        undo_btn = page.locator('[data-action="undo-clear"]')
        assert await undo_btn.is_visible()
        assert str(items_before_clear) in await undo_btn.inner_text()
        await undo_btn.click()
        assert await page.locator('.calc-history-item').count() == items_before_clear
        assert 'Restored' in await page.locator('[data-role="announcer"]').inner_text()
        assert await page.locator('.calc-history-item').first.is_visible()
        assert await page.locator('.calc-history-item').first.is_visible()

        # Per-entry delete and persistence of that deletion.
        before_delete = await page.locator('.calc-history-item').count()
        await page.locator('.calc-history-item [data-action="delete-entry"]').first.click()
        assert await page.locator('.calc-history-item').count() == before_delete - 1
        await page.reload(wait_until='load')
        await page.wait_for_function("() => window.tapeDemo && window.tapeDemo.tape")
        assert await page.locator('.calc-history-item').count() == before_delete - 1

        # -- corrupt storage recovers ----------------------------------------
        assert not errors, f'browser errors before corrupt-storage check: {errors}'
        await page.evaluate("""() => {
          localStorage.setItem('eqe.calculator.history', 'not json');
          localStorage.setItem('eqe.calculator.settings', '{bad');
        }""")
        errors.clear()
        await page.reload(wait_until='load')
        await page.wait_for_function("() => window.tapeDemo && window.tapeDemo.tape")
        assert await page.locator('.calc-history-item').count() == 0
        assert 'No calculations yet' in await page.locator('[data-role="history-wrap"]').inner_text()
        assert await page.locator('[data-role="digits"]').input_value() == '10'
        assert await page.locator('[data-action="set-angle"][data-value="deg"]').get_attribute('aria-pressed') == 'true'
        # Writing still works after corrupt data is replaced.
        await page.evaluate("window.tapeDemo.showSample('fraction')")
        assert await page.locator('.calc-history-item').count() == 1
        assert await page.evaluate("window.tapeDemo.tape.getAns(1).text") == '1/2'

        assert not errors, f'browser errors: {errors}'
        await browser.close()


def main():
    try:
        import playwright  # noqa: F401
    except Exception:
        print('SKIP: playwright not installed')
        return 0
    with running_server(ROOT, label='calculator_tape') as server:
        print(server_summary(server))
        try:
            asyncio.run(run(server.base))
        except Exception as exc:
            message = str(exc)
            if 'Executable doesn' in message or 'BrowserType.launch' in message:
                print('SKIP: chromium not installed for Playwright:', exc)
                return 0
            raise
    print('Calculator tape browser checks passed')
    return 0
if __name__ == '__main__':
    raise SystemExit(main())
