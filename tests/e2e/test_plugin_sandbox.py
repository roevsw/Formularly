"""Browser checks for the sandboxed plugin loader.

Starts the Formularly server on a free port, opens the editor in headless
Chromium, and exercises the permission dialog, sandboxed worker execution,
permission checks, network allowlists, declarative JSON plugins, source
auditing and the sandboxed-iframe fallback. Playwright is optional; the script
prints SKIP and exits 0 when it is not installed.
"""
from __future__ import annotations

import json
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


def free_port() -> int:
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def plugin_source(plugin_id, name, permissions, install_body='', templates='[]', symbols='[]', allowed_origins=None):
    manifest = {
        'id': plugin_id, 'name': name, 'version': '1.0.0',
        'description': 'Browser test plugin', 'author': 'Formularly tests',
        'permissions': permissions,
    }
    if allowed_origins is not None:
        manifest['allowedOrigins'] = allowed_origins
    return f"""export default {{
  manifest: {json.dumps(manifest)},
  async install(api) {{ {install_body} }},
  templates: {templates},
  symbols: {symbols},
}};"""


def run_checks(page, base: str) -> None:
    page.wait_for_function(
        "() => window.EquationEditor && window.EquationEditor.loadPlugin && document.querySelectorAll('.template-btn').length > 0",
        timeout=10000,
    )

    # The bundled example plugin is trusted in-page code.
    page.wait_for_function("() => window.EquationEditor.plugins.some(p => p.manifest?.id === 'physics-pack')", timeout=5000)
    builtins = page.evaluate("() => window.EquationEditor.plugins.filter(p => p.manifest.id === 'physics-pack').map(p => ({sandboxed: p.sandboxed, permissions: p.permissions}))")
    assert builtins and builtins[0]['sandboxed'] is False, builtins
    tabs = page.locator('#template-tabs .cat-tab').all_inner_texts()
    assert any('Physics' in tab for tab in tabs), tabs

    # 1. Permission dialog: cancel leaves the plugin unloaded.
    page.locator('#btn-plugins').click()
    page.locator('#plugin-url').fill('./plugins/e2e-probe.js')
    page.locator('#plugin-load').click()
    page.wait_for_selector('#plugin-approve')
    dialog = page.locator('#modal-body').inner_text()
    assert 'E2E Probe' in dialog, dialog
    assert 'templates' in dialog and 'document:read' in dialog, dialog
    assert 'e2e-probe.js' in dialog, dialog
    page.locator('#plugin-cancel').click()
    page.wait_for_function("() => document.querySelector('#modal-backdrop').hidden")
    assert page.evaluate("() => window.EquationEditor.plugins.some(p => p.manifest?.id === 'e2e-probe')") is False

    # 2. Approve the same plugin and inspect the sandboxed result.
    page.locator('#btn-plugins').click()
    page.locator('#plugin-url').fill('./plugins/e2e-probe.js')
    page.locator('#plugin-load').click()
    page.wait_for_selector('#plugin-approve')
    page.locator('#plugin-approve').click()
    page.wait_for_function("() => window.EquationEditor.plugins.some(p => p.manifest?.id === 'e2e-probe' && p.sandboxed)", timeout=8000)
    record = page.evaluate("""() => {
      const p = window.EquationEditor.plugins.find(entry => entry.manifest?.id === 'e2e-probe');
      return {
        sandboxed: p.sandboxed, kind: p.kind, permissions: p.permissions, warnings: p.warnings,
        templates: p.templates.map(t => ({id: t.id, name: t.name, latex: t.latex || ''})),
        symbols: p.symbols.map(s => ({char: s.char, name: s.name})),
      };
    }""")
    assert record['sandboxed'] is True and record['kind'] == 'module', record
    assert record['permissions'] == ['templates', 'symbols', 'notifications', 'document:read', 'render'], record
    assert [t['id'] for t in record['templates']] == ['e2e-probe-template', 'e2e-inline'], record
    assert record['symbols'] == [{'char': '★', 'name': 'E2E STAR'}], record
    probe = json.loads(next(t['latex'] for t in record['templates'] if t['id'] == 'e2e-probe-template'))
    for key in ('document', 'localStorage', 'sessionStorage', 'process', 'parent', 'pageDocument'):
        assert probe[key] == 'undefined', (key, probe)
    assert 'blocked' in probe['network'], probe
    assert not probe['protocol'].startswith(('http', 'https')), probe
    # The registered template is present in the palette and inserts.
    page.locator('#template-tabs .cat-tab', has_text='Plugins').first.click()
    page.wait_for_selector('.template-btn[data-template-id="e2e-inline"]')
    page.locator('.template-btn[data-template-id="e2e-inline"]').click()
    page.wait_for_timeout(200)
    assert 'a+b' in page.locator('#latex-input').input_value().replace(' ', '')

    # 3. API permission checks inside the browser worker.
    denied = page.evaluate("""async () => {
      const before = window.EquationEditor.api.latex;
      const record = await window.EquationEditor.loadPlugin('./plugins/e2e-denied.js', { onApproval: async () => true });
      const after = window.EquationEditor.api.latex;
      return {latex: record.templates[0].latex, unchanged: before === after, permissions: record.permissions};
    }""")
    outcomes = json.loads(denied['latex'])
    assert 'Permission denied' in outcomes['insertLatex'], outcomes
    assert 'Permission denied' in outcomes['getLatex'], outcomes
    assert denied['unchanged'] is True, denied

    # 4. Source audit rejects fetch without the network permission.
    audit = page.evaluate("""async () => {
      try { await window.EquationEditor.loadPlugin('./plugins/e2e-audit.js', { onApproval: async () => true }); return {ok: true}; }
      catch (error) { return {ok: false, code: error.code, message: error.message}; }
    }""")
    assert audit['ok'] is False and audit['code'] == 'E_NETWORK', audit
    assert 'fetch' in audit['message'], audit

    # 5. Network permission is limited to the manifest allowlist.
    network = page.evaluate("""async () => {
      const record = await window.EquationEditor.loadPlugin('./plugins/e2e-network.js', { onApproval: async () => true });
      return JSON.parse(record.templates[0].latex);
    }""")
    assert network['allowed'].startswith('200'), network
    assert 'not allowed' in network['blocked'], network

    # 6. Declarative JSON plugins load without code execution.
    data = page.evaluate("""async () => {
      const record = await window.EquationEditor.loadPlugin('./plugins/e2e-data.json', { onApproval: async () => true });
      return {kind: record.kind, sandboxed: record.sandboxed, templates: record.templates.map(t => t.id), symbols: record.symbols.map(s => s.char)};
    }""")
    assert data == {'kind': 'json', 'sandboxed': False, 'templates': ['e2e-data-template'], 'symbols': ['λ']}, data

    # 7. Same-origin imports are resolved and executed inside the worker.
    imported = page.evaluate("""async () => {
      const record = await window.EquationEditor.loadPlugin('./plugins/e2e-import.js', { onApproval: async () => true });
      return record.templates.map(t => ({id: t.id, latex: t.latex}));
    }""")
    assert imported == [{'id': 'e2e-import-template', 'latex': 'x'}], imported

    # 8. The sandboxed-iframe backend works when workers are unavailable.
    iframe = page.evaluate("""async () => {
      const [{createPluginHost}, {createIframeIsolate}] = await Promise.all([
        import('./js/core/plugin-sandbox.js'), import('./js/core/plugin-isolate.js'),
      ]);
      const added = [];
      const host = createPluginHost({
        api: { registerTemplate: t => added.push(t.id), registerSymbol: s => added.push(s.char), toast: () => {} },
        policy: { baseUrl: location.href, autoApprove: true, timeoutMs: 5000 },
        isolateFactory: () => createIframeIsolate(document),
        fetchImpl: fetch,
      });
      const record = await host.loadFromUrl('./plugins/e2e-iframe.js');
      return {id: record.manifest.id, sandboxed: record.sandboxed, templates: record.templates.map(t => t.id), added};
    }""")
    assert iframe['id'] == 'e2e-iframe' and iframe['sandboxed'] is True, iframe
    assert iframe['added'] == ['e2e-iframe-template'], iframe


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        print(f'SKIP: Playwright is not available ({exc})')
        return 0
    with running_server(ROOT, label='plugin_sandbox') as server:
        print(server_summary(server))
        base = server.base
        routes = {
            '/plugins/e2e-probe.js': plugin_source(
                'e2e-probe', 'E2E Probe',
                ['templates', 'symbols', 'notifications', 'document:read', 'render'],
                install_body="""
                  const network = globalThis['fe' + 'tch'];
                  let networkMessage = 'not called';
                  try { await network('https://example.org/'); networkMessage = 'allowed'; }
                  catch (error) { networkMessage = error.message; }
                  const probe = {
                    document: typeof document,
                    localStorage: typeof localStorage,
                    sessionStorage: typeof sessionStorage,
                    process: typeof process,
                    parent: typeof window.parent,
                    pageDocument: typeof window.document,
                    network: networkMessage,
                    protocol: typeof location !== 'undefined' ? location.protocol : 'none',
                  };
                  api.registerTemplate({ id: 'e2e-probe-template', name: 'E2E Probe Template', latex: JSON.stringify(probe) });
                  api.registerSymbol({ char: '★', name: 'E2E STAR' });
                  await api.toast('E2E probe ready', 'info', 1200);
                """,
                templates="[{ id: 'e2e-inline', name: 'E2E Inline', latex: 'a+b' }]",
            ),
            '/plugins/e2e-denied.js': plugin_source(
                'e2e-denied', 'E2E Denied', ['templates'],
                install_body="""
                  const outcomes = {};
                  try { await api.insertLatex('x'); outcomes.insertLatex = 'allowed'; } catch (error) { outcomes.insertLatex = error.message; }
                  try { await api.getLatex(); outcomes.getLatex = 'allowed'; } catch (error) { outcomes.getLatex = error.message; }
                  api.registerTemplate({ id: 'e2e-denied-template', name: 'E2E Denied Template', latex: JSON.stringify(outcomes) });
                """,
            ),
            '/plugins/e2e-audit.js': plugin_source(
                'e2e-audit', 'E2E Audit', ['templates'],
                install_body="await fetch('https://example.org/');",
            ),
            '/plugins/e2e-network.js': plugin_source(
                'e2e-network', 'E2E Network', ['templates', 'network'],
                install_body=f"""
                  const results = {{}};
                  try {{ const response = await fetch('{base}/api/health'); results.allowed = response.status + ':' + (await response.text()).slice(0, 20); }}
                  catch (error) {{ results.allowed = 'error: ' + error.message; }}
                  try {{ await fetch('https://blocked.example.org/data.json'); results.blocked = 'allowed'; }}
                  catch (error) {{ results.blocked = error.message; }}
                  api.registerTemplate({{ id: 'e2e-network-template', name: 'E2E Network Template', latex: JSON.stringify(results) }});
                """,
                allowed_origins=[base],
            ),
            '/plugins/e2e-data.json': json.dumps({
                'manifest': {'id': 'e2e-data', 'name': 'E2E Data', 'version': '1.0.0', 'permissions': ['templates', 'symbols']},
                'templates': [{'id': 'e2e-data-template', 'name': 'E2E Data Template', 'category': 'e2e', 'categoryName': 'E2E Data', 'latex': r'\sqrt{2}'}],
                'symbols': [{'char': 'λ', 'name': 'LAMBDA', 'latex': [r'\lambda']}],
            }),
            '/plugins/e2e-import.js': "import * as A from '/js/core/ast.js';\n" + plugin_source(
                'e2e-import', 'E2E Import', ['templates'],
                install_body="api.registerTemplate({ id: 'e2e-import-template', name: 'E2E Import Template', latex: typeof A.createMath === 'function' ? 'x' : 'missing' });",
            ),
            '/plugins/e2e-iframe.js': plugin_source(
                'e2e-iframe', 'E2E Iframe', ['templates'],
                install_body="api.registerTemplate({ id: 'e2e-iframe-template', name: 'E2E Iframe Template', latex: 'x^2' });",
            ),
        }
        contents = {path: ('application/json' if path.endswith('.json') else 'text/javascript') for path in routes}

        def handle_route(route):
            for suffix, body in routes.items():
                if route.request.url.endswith(suffix):
                    route.fulfill(status=200, content_type=contents[suffix], body=body)
                    return
            route.fulfill(status=404, content_type='text/plain', body='not found')

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                context = browser.new_context(viewport={'width': 1280, 'height': 900}, service_workers='block')
                show_palettes(context)
                page = context.new_page()
                page.set_default_timeout(8000)
                errors = []
                page.on('pageerror', lambda exc: errors.append(f'pageerror: {exc}'))
                page.on('console', lambda msg: errors.append(f'console: {msg.text}') if msg.type == 'error' else None)
                page.route('**/plugins/e2e-*', handle_route)
                page.goto(base + '/', wait_until='domcontentloaded')
                run_checks(page, base)
                assert not errors, errors
                context.close()
            finally:
                browser.close()
        print('Plugin sandbox browser checks passed')
        return 0

if __name__ == '__main__':
    raise SystemExit(main())
