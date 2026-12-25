"""Browser end-to-end checks for Formularly's application menu bar.

Starts a local server, drives the app in headless Chromium and checks the
menu bar, its commands and shortcuts in the main window and in the equation
editor focus window: document commands (new, open, save, save as, close,
print, exit), editing commands, view toggles, Format/Style/Size commands and
dialogs, Preferences dialogs, equation preference files, and that Formularly's
own tools remain reachable.  Screenshots are written to the directory named by
FORMULARLY_MENU_SHOTS when set.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import tempfile
import unicodedata
from pathlib import Path

_E2E_DIR = Path(__file__).resolve().parent
if str(_E2E_DIR) not in sys.path:
    sys.path.insert(0, str(_E2E_DIR))
from server_support import running_server, server_summary  # noqa: E402

# Copy puts the Formularly equation on the clipboard: as text where the
# Windows clipboard bridge is missing, otherwise as Formularly's own data
# (no plain text, so Word pastes the object), read back through the service.
CLIPBOARD_HAS = """async (needle) => { let text = ""; try { text = await navigator.clipboard.readText(); } catch (e) { text = ""; } if (text.includes(needle)) return true; try { const r = await fetch("/api/clipboard/equation"); const j = await r.json(); return !!(j && j.payload && String(j.payload.latex || "").includes(needle)); } catch (e) { return false; } }"""


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

# ---------------------------------------------------------------------------
# Menu discovery helper
# ---------------------------------------------------------------------------
ELLIPSES = '\u2026'
ARROWS = '\u25b8\u25b6\u203a\u00bb'
SHORTCUT_RE = re.compile(
    r'\s*(?:(?:Ctrl|Control|Alt|Shift|Cmd|Command|Meta|Win|Super|F\d{1,2})'
    r'(?:\s*\+\s*(?:Ctrl|Control|Alt|Shift|Cmd|Command|Meta|Win|Super|F\d{1,2}|[A-Za-z0-9;:.,/\\\[\]=+\-]))*)'
    r'\s*$'
)


def norm_text(text):
    text = unicodedata.normalize('NFKC', text or '')
    text = text.replace(ELLIPSES, '...')
    for ch in ARROWS:
        text = text.replace(ch, '')
    text = text.replace('\u2713', '').replace('\u2714', '').replace('\u2022', '')
    return re.sub(r'\s+', ' ', text).strip()


def strip_shortcut(text):
    text = norm_text(text)
    prev = None
    while prev != text:
        prev = text
        text = SHORTCUT_RE.sub('', text).strip()
    return text


def matches_label(candidate, wanted):
    wanted_norm = strip_shortcut(norm_text(wanted)).lower().rstrip('.')
    best = 0
    for variant in (candidate, norm_text(candidate), candidate.split('\n')[0], strip_shortcut(candidate)):
        v = strip_shortcut(variant).lower().rstrip('.')
        if v == wanted_norm:
            best = max(best, 100)
        elif v.startswith(wanted_norm + ' ') or v.startswith(wanted_norm + '('):
            best = max(best, 80)
        elif v.startswith(wanted_norm):
            best = max(best, 50)
    return best


COLLECT_JS = r"""
(root) => {
  const out = [];
  const seen = new Set();
  for (const el of root.querySelectorAll('*')) {
    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute('role') || '';
    const cls = typeof el.className === 'string' ? el.className : '';
    const id = el.id || '';
    const looks = role === 'menuitem' || role === 'menuitemcheckbox' || role === 'menuitemradio' || role === 'menu' ||
      /(^|[-_ ])(menu|menubar|dropdown)([-_ ]|$)/i.test(cls + ' ' + id) ||
      el.hasAttribute('data-menu-item') || el.hasAttribute('data-menu-command') ||
      el.hasAttribute('data-command') || el.hasAttribute('data-menu');
    if (!looks || seen.has(el)) continue;
    seen.add(el);
    const r = el.getBoundingClientRect();
    const style = getComputedStyle(el);
    if (!(r.width > 0 && r.height > 0)) continue;
    if (style.visibility === 'hidden' || style.display === 'none') continue;
    const inMenubar = el.getAttribute('role') !== 'menubar' && !!el.closest('[role="menubar"]') && !el.closest('[role="menu"]');
    const labelEl = el.querySelector(':scope > .menu-label, :scope > [data-menu-label], :scope > .label');
    const text = ((labelEl ? labelEl.innerText : el.innerText) || el.textContent || '').trim();
    out.push({
      tag, role, cls: String(cls), id, text, inMenubar,
      haspopup: el.getAttribute('aria-haspopup') || '',
      expanded: el.getAttribute('aria-expanded') || '',
      pressed: el.getAttribute('aria-pressed') || '',
      checked: el.getAttribute('aria-checked') || '',
      disabled: !!(el.disabled || el.getAttribute('aria-disabled') === 'true' || /(^|\s)disabled(\s|$)/.test(String(cls))),
      rect: { x: r.x, y: r.y, w: r.width, h: r.height },
      aria: el.getAttribute('aria-keyshortcuts') || '',
    });
  }
  return out;
}
"""


class MenuDriver:
    def __init__(self, page):
        self.page = page

    async def collect(self):
        return await self.page.evaluate(COLLECT_JS, await self.page.query_selector(':root'))

    async def _element_for(self, info):
        handle = await self.page.evaluate_handle(
            """(info) => {
              for (const el of document.querySelectorAll('*')) {
                const r = el.getBoundingClientRect();
                if (Math.abs(r.x - info.rect.x) > 0.8 || Math.abs(r.y - info.rect.y) > 0.8) continue;
                if (Math.abs(r.width - info.rect.w) > 0.8 || Math.abs(r.height - info.rect.h) > 0.8) continue;
                const labelEl = el.querySelector(':scope > .menu-label, :scope > [data-menu-label], :scope > .label');
                const t = ((labelEl ? labelEl.innerText : el.innerText) || el.textContent || '').trim();
                if (t !== info.text) continue;
                return el;
              }
              return null;
            }""",
            info,
        )
        return handle.as_element()

    async def top_names(self):
        items = await self.collect()
        tops = [it for it in items if it['inMenubar'] and it['role'] in ('menuitem', 'menuitemcheckbox', 'menuitemradio')]
        if not tops:
            tops = [it for it in items if it['inMenubar']]
        return [strip_shortcut(it['text']) for it in tops]

    async def top_trigger(self, name):
        items = await self.collect()
        cands = [it for it in items if it['inMenubar'] and matches_label(it['text'], name)]
        if not cands:
            cands = [it for it in items if matches_label(it['text'], name) and it['role'] != 'menu']
        if not cands:
            return None
        cands.sort(key=lambda it: (-matches_label(it['text'], name), it['rect']['y'], it['rect']['x']))
        info = cands[0]
        return info, await self._element_for(info)

    async def visible_menu_items(self):
        items = await self.collect()
        popup = [it for it in items if not it['inMenubar'] and it['role'] in ('menuitem', 'menuitemcheckbox', 'menuitemradio')]
        if popup:
            return popup
        return [it for it in items if not it['inMenubar'] and it['role'] != 'menu']

    async def has_visible_popup(self):
        return bool(await self.visible_menu_items())

    async def open_top(self, name):
        found = await self.top_trigger(name)
        assert found, f'Menu {name!r} not found'
        info, trigger = found
        await trigger.click()
        await self.page.wait_for_timeout(160)
        if not await self.has_visible_popup():
            await trigger.hover()
            await self.page.wait_for_timeout(160)
        if not await self.has_visible_popup():
            await trigger.click()
            await self.page.wait_for_timeout(140)
        assert await self.has_visible_popup(), f'Menu {name!r} did not open'
        return info

    async def find_item(self, label, quality_min=50):
        items = await self.visible_menu_items()
        scored = []
        for it in items:
            q = matches_label(it['text'], label)
            if q >= quality_min:
                scored.append((q, it))
        if not scored:
            return None
        scored.sort(key=lambda pair: (-pair[0], pair[1]['rect']['y'], pair[1]['rect']['x']))
        best = scored[0][1]
        return best, await self._element_for(best)

    async def require_item(self, label, surface=''):
        found = await self.find_item(label)
        assert found, f'{label!r} missing from {surface}'
        return found[0]

    async def open_submenu(self, label):
        found = await self.find_item(label)
        assert found, f'Submenu {label!r} not found'
        info, handle = found
        before = {it['text'] for it in await self.visible_menu_items()}
        await handle.hover()
        await self.page.wait_for_timeout(220)
        after = await self.visible_menu_items()
        if not [it for it in after if it['text'] not in before]:
            await handle.click()
            await self.page.wait_for_timeout(200)
        return info

    async def click_item(self, label):
        found = await self.find_item(label)
        assert found, f'Menu entry {label!r} not found'
        info, handle = found
        await handle.click()
        await self.page.wait_for_timeout(240)
        return info

    async def click_path(self, path):
        await self.open_top(path[0])
        for label in path[1:-1]:
            await self.open_submenu(label)
        return await self.click_item(path[-1])

    async def open_path(self, path):
        await self.open_top(path[0])
        for label in path[1:]:
            await self.open_submenu(label)

    async def labels(self):
        return [norm_text(it['text']) for it in await self.visible_menu_items()]

    async def clear_menu(self):
        for _ in range(4):
            still = await self.collect()
            if not [it for it in still if not it['inMenubar'] and it['role'] in ('menuitem', 'menuitemcheckbox', 'menuitemradio')]:
                break
            await self.page.keyboard.press('Escape')
            await self.page.wait_for_timeout(100)


# ---------------------------------------------------------------------------
# Page mocks
# ---------------------------------------------------------------------------
WIN_MOCKS = r"""
(() => {
  window.__printed = 0;
  window.print = function () { window.__printed += 1; };
  window.__opened = [];
  window.open = function (url, target, features) {
    window.__opened.push({ url: String(url), target: target || '', features: features || '' });
    return { focus() {}, close() {}, closed: false, opener: null, location: { href: String(url) } };
  };
  window.__closed = 0;
  window.close = function () { window.__closed += 1; };
})();
"""

PICKER_INIT = r"""
(() => {
  window.__picker = { calls: [], chunks: [], closed: 0, name: 'Chosen equation.eqe', cancel: false };
  window.showSaveFilePicker = async function (options) {
    window.__picker.calls.push({ suggestedName: options?.suggestedName || '', types: options?.types || [] });
    if (window.__picker.cancel) { const err = new Error('cancelled'); err.name = 'AbortError'; throw err; }
    const name = window.__picker.name;
    return {
      name, kind: 'file',
      queryPermission: async () => 'granted',
      requestPermission: async () => 'granted',
      createWritable: async () => ({
        write: async (data) => { window.__picker.chunks.push(typeof data === 'string' ? data : String(data)); },
        close: async () => { window.__picker.closed += 1; },
      }),
    };
  };
})();
"""

BRIDGE_INIT = r"""
(() => {
  const state = {
    calls: [], savePath: '', saveWritten: false, saveCanceled: false,
    openPath: '', openContents: '', openCanceled: false,
    print: 0, exit: 0, closeWindow: 0, mathInput: '', mathInputCalls: 0,
  };
  window.__bridge = state;
  window.formularlyDesktop = {
    isDesktop: true,
    saveFileDialog: async (options) => {
      state.calls.push({ method: 'saveFileDialog', suggestedName: options?.suggestedName || '',
        title: options?.title || options?.name || '',
        contents: options?.contents ?? options?.content ?? options?.data ?? '', mime: options?.mime || '' });
      if (state.saveCanceled) return { canceled: true };
      const path = state.savePath || '/tmp/formularly-menu-check/Equation.eqe';
      const name = path.split(/[\\/]/).pop();
      return state.saveWritten ? { path, name, written: true } : { path, name };
    },
    writeFile: async (path, contents) => {
      state.calls.push({ method: 'writeFile', path, contents });
      state.written = { path, contents };
      return { ok: true };
    },
    openFileDialog: async (options) => {
      state.calls.push({ method: 'openFileDialog', title: options?.title || '' });
      if (state.openCanceled) return { canceled: true };
      return state.openPath || '/tmp/formularly-menu-check/Input.eqe';
    },
    readFile: async (path) => {
      state.calls.push({ method: 'readFile', path });
      return state.openContents || '';
    },
    print: async () => { state.print += 1; return true; },
    exit: async () => { state.exit += 1; return true; },
    closeWindow: async () => { state.closeWindow += 1; return true; },
    openMathInputPanel: async () => { state.mathInputCalls += 1; return state.mathInput || ''; },
    openFocus: async (url) => { state.focusUrl = url; return true; },
  };
})();
"""

# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
async def open_page(browser, base, init_scripts=(), query=''):
    ctx = await browser.new_context(viewport={'width': 1600, 'height': 1000}, accept_downloads=True)
    await ctx.grant_permissions(['clipboard-read', 'clipboard-write'])
    for script in init_scripts:
        await ctx.add_init_script(script)
    page = await ctx.new_page()
    errors, console_errors = [], []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('console', lambda m: console_errors.append(m.text) if m.type == 'error' else None)
    await page.goto(base + '/' + query, wait_until='load')
    await page.wait_for_timeout(900)
    return ctx, page, errors, console_errors


async def shot(page, shots, name):
    if shots:
        (shots / f'{name}.png').parent.mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=str(shots / f'{name}.png'))


async def set_latex(page, latex):
    await page.locator('#latex-input').fill(latex)
    await page.locator('#btn-apply-latex').click()
    await page.wait_for_timeout(260)


async def select_all(page):
    await page.locator('#equation-editor').click()
    await page.keyboard.press('Control+A')
    await page.wait_for_timeout(180)
    assert await page.locator('.eqe-selection-rect').count() >= 1, 'Ctrl+A did not select the equation'


async def doc_children(page):
    return await page.evaluate('window.EquationEditor.api.doc.children')


async def doc_latex(page):
    return await page.locator('#latex-input').input_value()


async def modal_info(page):
    return await page.evaluate("""() => {
      const b = document.querySelector('#modal-backdrop');
      if (!b || b.hidden) return null;
      const body = document.querySelector('#modal-body');
      const footer = document.querySelector('#modal-footer');
      return {
        title: document.querySelector('#modal-title').textContent,
        bodyText: body.innerText,
        fields: [...body.querySelectorAll('input,select,textarea,button')].map(el => ({ id: el.id, tag: el.tagName.toLowerCase(), type: el.type || '', value: el.value ?? '' })),
        buttons: [...footer.querySelectorAll('button')].map(el => ({ id: el.id, text: (el.innerText || '').trim() })),
      };
    }""")


async def close_modal(page):
    if await page.locator('#modal-backdrop').is_visible():
        await page.locator('#modal-close').click()
        await page.wait_for_timeout(160)


async def toast_texts(page):
    return await page.evaluate("[...document.querySelectorAll('.toast, #toast-container > *, [role=status]')].map(el => (el.innerText || el.textContent || '').trim()).filter(Boolean)")


def check_clean(errors, console_errors):
    assert not errors, f'page errors: {errors}'
    filtered = [e for e in console_errors if 'Failed to load resource' not in e or '/api/ole/pending' not in e]
    assert not filtered, f'console errors: {filtered}'


# ---------------------------------------------------------------------------
# Expected menus
# ---------------------------------------------------------------------------
TOP_MENUS = ['File', 'Edit', 'View', 'Format', 'Style', 'Size', 'Preferences', 'Help']
MENU_ENTRIES = {
    'File': ['New', 'Open…', 'Close', 'Save', 'Save As…', 'Print…', 'Exit'],
    'Edit': ['Undo', 'Redo', 'Cut', 'Copy', 'Paste', 'Clear', 'Insert Symbol…', 'Open Math Input Panel…', 'Select All'],
    'View': ['Zoom', 'Show All', 'Show Nesting', 'Symbol Palettes', 'Template Palettes', 'Small Bar', 'Large Tabbed Bar', 'Small Tabbed Bar', 'Toolbar', 'Ruler', 'View in Wolfram Alpha'],
    'Format': ['Align Left', 'Align Center', 'Align Right', 'Align at =', 'Align at .', 'Align at Top', 'Align at Center', 'Align at Bottom', 'Color', 'Line Spacing…', 'Matrix', 'Fence Alignment…', 'Inline Equation', 'Reset Nudge', 'Define Spacing…'],
    'Style': ['Math', 'Text', 'Function', 'Variable', 'Greek-Symbol', 'Vector-Matrix', 'User 1', 'User 2', 'Other…', 'Define…'],
    'Size': ['Full', 'Subscript', 'Sub-Subscript', 'Symbol', 'Sub-Symbol', 'User 1', 'User 2', 'Other…', 'Smaller', 'Larger', 'Reset Smaller/Larger', 'Define…'],
    'Preferences': ['Cut and Copy Preferences…', 'Web and GIF Preferences…', 'Functions Recognized…', 'Workspace Preferences…', 'Customize Keyboard…', 'Object Editing Preferences…', 'Equation Preferences'],
    'Help': [],
}
MENU_SHORTCUTS = {
    ('File', 'New'): 'Ctrl+N',
    ('File', 'Open…'): 'Ctrl+O',
    ('File', 'Close'): 'Ctrl+F4',
    ('File', 'Save'): 'Ctrl+S',
    ('File', 'Print…'): 'Ctrl+P',
    ('File', 'Exit'): 'Alt+F4',
    ('Edit', 'Undo'): 'Ctrl+Z',
    ('Edit', 'Redo'): 'Ctrl+Y',
    ('Edit', 'Cut'): 'Ctrl+X',
    ('Edit', 'Copy'): 'Ctrl+C',
    ('Edit', 'Paste'): 'Ctrl+V',
    ('Edit', 'Open Math Input Panel…'): 'Ctrl+Shift+M',
    ('Edit', 'Select All'): 'Ctrl+A',
    ('View', 'Show All'): 'Ctrl+Shift+Y',
    ('View', 'Show Nesting'): 'Ctrl+Shift+N',
    ('View', 'Symbol Palettes'): 'Ctrl+Alt+K',
    ('View', 'Template Palettes'): 'Ctrl+Alt+T',
    ('View', 'Small Bar'): 'Ctrl+Alt+F',
    ('View', 'Large Tabbed Bar'): 'Ctrl+Alt+L',
    ('View', 'Small Tabbed Bar'): 'Ctrl+Alt+S',
    ('View', 'Toolbar'): 'Ctrl+Alt+B',
    ('View', 'Ruler'): 'Ctrl+Alt+R',
    ('Format', 'Align Left'): 'Ctrl+Shift+L',
    ('Format', 'Align Center'): 'Ctrl+Shift+J',
    ('Format', 'Align Right'): 'Ctrl+Shift+R',
    ('Size', 'Smaller'): 'Ctrl+;',
    ('Size', 'Larger'): 'Ctrl+:',
}


def norm_shortcut(text):
    return text.replace('\u00a0', ' ').replace(' ', '').lower()


# ---------------------------------------------------------------------------
# Menu structure and screenshots
# ---------------------------------------------------------------------------
async def check_menu_structure(page, driver, shots, prefix):
    names = await driver.top_names()
    assert names == TOP_MENUS, f'top-level menus: {names}'
    for top in TOP_MENUS:
        await driver.open_top(top)
        labels = await driver.labels()
        await shot(page, shots, f'{prefix}-{top.lower()}')
        for entry in MENU_ENTRIES[top]:
            info = await driver.require_item(entry, f'{top} menu')
            if (top, entry) in MENU_SHORTCUTS:
                combo = MENU_SHORTCUTS[(top, entry)]
                text = norm_shortcut(norm_text(info['text']) + ' ' + info['aria'])
                assert norm_shortcut(combo) in text, f'{top} > {entry} shortcut {combo!r} missing from {info["text"]!r}'
        if top == 'Help':
            assert len(labels) >= 3, labels
        await driver.clear_menu()


async def check_submenus(page, driver, shots, prefix):
    # View > Zoom
    await driver.open_path(['View', 'Zoom'])
    labels = await driver.labels()
    await shot(page, shots, f'{prefix}-view-zoom')
    for wanted in ['Zoom In', 'Zoom Out', '100%', '150%', '200%', '300%', 'Other…']:
        assert any(matches_label(label, wanted) >= 80 for label in labels), (wanted, labels)
    await driver.clear_menu()

    # Format > Color
    await driver.open_path(['Format', 'Color'])
    labels = await driver.labels()
    await shot(page, shots, f'{prefix}-format-color')
    for wanted in ['Default colour', 'Black', 'Red', 'Green', 'Blue', 'Other…', 'Edit Color Menu…']:
        assert any(matches_label(label, wanted) >= 80 for label in labels), (wanted, labels)
    await driver.clear_menu()

    # Preferences > Equation Preferences
    await driver.open_path(['Preferences', 'Equation Preferences'])
    labels = await driver.labels()
    await shot(page, shots, f'{prefix}-preferences-equation-preferences')
    for wanted in ['Load from Factory Settings…', 'Load from Preferences for New Equations', 'Load from File…', 'Save to Preferences for New Equations', 'Save to File…']:
        assert any(matches_label(label, wanted) >= 80 for label in labels), (wanted, labels)
    await driver.clear_menu()


async def check_tools_available(page):
    export_btn = page.locator('#btn-export')
    if not await export_btn.count():
        export_btn = page.get_by_role('button', name='Export')
    await export_btn.click()
    await page.wait_for_timeout(350)
    assert await page.locator('#modal-backdrop').is_visible()
    assert await page.locator('#modal-title').inner_text() == 'Export equation'
    assert await page.locator('#export-format option').count() >= 35
    await page.locator('#modal-close').click()
    await page.wait_for_timeout(150)

    share_btn = page.locator('#btn-share')
    if not await share_btn.count():
        share_btn = page.get_by_role('button', name='Share')
    await share_btn.click()
    await page.wait_for_timeout(250)
    assert await page.locator('#modal-title').inner_text() == 'Collaborate'
    await page.locator('#modal-close').click()
    await page.wait_for_timeout(120)

    plugins_btn = page.locator('#btn-plugins')
    if not await plugins_btn.count():
        plugins_btn = page.get_by_role('button', name='Plugins')
    await plugins_btn.click()
    await page.wait_for_timeout(250)
    assert await page.locator('#modal-title').inner_text() == 'Plugins'
    await page.locator('#modal-close').click()
    await page.wait_for_timeout(120)

    theme_btn = page.locator('#btn-theme')
    if not await theme_btn.count():
        theme_btn = page.get_by_role('button', name='Theme')
    before = await page.evaluate('document.documentElement.dataset.theme')
    await theme_btn.click()
    await page.wait_for_timeout(150)
    after = await page.evaluate('document.documentElement.dataset.theme')
    assert after and after != before, (before, after)
    await theme_btn.click()
    await page.wait_for_timeout(150)
    assert await page.evaluate('document.documentElement.dataset.theme') == before

    for panel in ['calculator', 'chemistry', 'solve', 'graph', 'handwriting', 'library', 'periodic', 'history', 'equation']:
        tab = page.locator(f'.mode-tab[data-panel="{panel}"]')
        assert await tab.count() == 1, panel
        await tab.click()
        await page.wait_for_timeout(180)
        content = page.locator(f'[data-panel-content="{panel}"]')
        assert await content.is_visible(), panel
        assert 'active' in (await content.get_attribute('class') or ''), panel
    await page.wait_for_timeout(150)


async def check_help_commands(page, driver, shots):
    await driver.click_path(['Help', 'Formularly Help'])
    await page.wait_for_timeout(250)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Help & quick reference', modal
    await close_modal(page)

    await driver.click_path(['Help', 'Keyboard Shortcuts'])
    await page.wait_for_timeout(250)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Keyboard shortcuts', modal
    assert await page.locator('[data-shortcut-id]').count() >= 40
    await shot(page, shots, 'dialog-keyboard-shortcuts')
    await close_modal(page)

    await driver.click_path(['Help', 'Word & PowerPoint Setup'])
    await page.wait_for_timeout(250)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Word, PowerPoint & desktop integration', modal
    await close_modal(page)

    await driver.click_path(['Help', 'About Formularly'])
    await page.wait_for_timeout(250)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'About Formularly', modal
    await shot(page, shots, 'dialog-about')
    await close_modal(page)


async def check_edit_commands(page, driver, shots):
    await driver.click_path(['File', 'New'])
    await page.wait_for_timeout(250)
    assert await doc_latex(page) == ''
    await page.locator('#equation-editor').click()
    await page.keyboard.type('x=1')
    await page.wait_for_timeout(250)
    assert await doc_latex(page) == 'x=1'

    # Undo / Redo through the menu and shortcuts
    await driver.open_top('Edit')
    undo_info = await driver.require_item('Undo', 'Edit menu')
    assert not undo_info['disabled'], 'Undo should be enabled after typing'
    await driver.click_item('Undo')
    await page.wait_for_timeout(200)
    assert await doc_latex(page) != 'x=1'
    await driver.open_top('Edit')
    redo_info = await driver.require_item('Redo', 'Edit menu')
    assert not redo_info['disabled'], 'Redo should be enabled after undo'
    await driver.click_item('Redo')
    await page.wait_for_timeout(200)
    assert await doc_latex(page) == 'x=1'
    await page.locator('#equation-editor').click()
    await page.keyboard.press('Control+Z')
    await page.wait_for_timeout(200)
    assert await doc_latex(page) != 'x=1', 'Ctrl+Z did not undo'
    await page.keyboard.press('Control+Y')
    await page.wait_for_timeout(200)
    assert await doc_latex(page) == 'x=1', 'Ctrl+Y did not redo'

    # Clear + undo
    await driver.click_path(['Edit', 'Clear'])
    await page.wait_for_timeout(200)
    assert await doc_latex(page) == ''
    await page.locator('#equation-editor').click()
    await page.keyboard.press('Control+Z')
    await page.wait_for_timeout(200)
    assert await doc_latex(page) == 'x=1'
    await driver.click_path(['Edit', 'Clear'])
    await page.wait_for_timeout(200)

    # Select All, Copy, Clear, Paste through the menu
    await set_latex(page, 'a+b')
    await page.locator('#equation-editor').click()
    await driver.click_path(['Edit', 'Select All'])
    await page.wait_for_timeout(200)
    assert await page.locator('.eqe-selection-rect').count() >= 1, 'Edit > Select All did not select'
    await driver.click_path(['Edit', 'Copy'])
    await page.wait_for_timeout(350)
    assert await page.evaluate(CLIPBOARD_HAS, 'a+b'), 'the equation is on the clipboard'
    await driver.click_path(['Edit', 'Clear'])
    await page.wait_for_timeout(250)
    assert await doc_latex(page) == ''
    await driver.click_path(['Edit', 'Paste'])
    await page.wait_for_timeout(400)
    assert await doc_latex(page) == 'a+b', await doc_latex(page)

    # Cut / Paste through the menu and shortcuts
    await select_all(page)
    await driver.click_path(['Edit', 'Cut'])
    await page.wait_for_timeout(350)
    assert await doc_latex(page) == ''
    assert await page.evaluate(CLIPBOARD_HAS, 'a+b'), 'the equation is on the clipboard'
    await driver.click_path(['Edit', 'Paste'])
    await page.wait_for_timeout(400)
    assert await doc_latex(page) == 'a+b'
    await select_all(page)
    await page.keyboard.press('Control+C')
    await page.wait_for_timeout(250)
    await driver.click_path(['Edit', 'Clear'])
    await page.wait_for_timeout(200)
    assert await doc_latex(page) == ''
    await page.locator('#equation-editor').click()
    await page.keyboard.press('Control+V')
    await page.wait_for_timeout(400)
    assert await doc_latex(page) == 'a+b'
    await select_all(page)
    await page.keyboard.press('Control+X')
    await page.wait_for_timeout(350)
    assert await doc_latex(page) == ''
    await page.keyboard.press('Control+V')
    await page.wait_for_timeout(400)
    assert await doc_latex(page) == 'a+b'

    # Insert Symbol dialog
    await driver.click_path(['Edit', 'Insert Symbol…'])
    await page.wait_for_timeout(350)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Insert Symbol', modal
    assert await page.locator('#insert-symbol-grid [data-symbol]').count() > 50
    await shot(page, shots, 'dialog-insert-symbol')
    await page.locator('#insert-symbol-view').select_option('description')
    await page.locator('#insert-symbol-description').fill('pi')
    await page.wait_for_timeout(350)
    first = page.locator('#insert-symbol-grid [data-symbol]').first
    symbol = await first.get_attribute('data-symbol')
    await first.click()
    await page.locator('[data-symbol-action="insert"]').click()
    await page.wait_for_timeout(300)
    assert await page.locator('#modal-backdrop').is_visible(), 'Insert Symbol dialog stays open after inserting'
    after_symbol = await doc_latex(page)
    assert symbol and (symbol in after_symbol or '\\pi' in after_symbol), (symbol, after_symbol)
    await page.locator('[data-symbol-action="close"]').click()
    await page.wait_for_timeout(250)
    assert not await page.locator('#modal-backdrop').is_visible(), 'Close ends the Insert Symbol dialog'

    # Math Input Panel dialog and shortcut
    await driver.click_path(['Edit', 'Open Math Input Panel…'])
    await page.wait_for_timeout(350)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Math Input Panel', modal
    await shot(page, shots, 'dialog-math-input-panel')
    await page.locator('#mip-text').fill('\\frac{1}{2}')
    await page.wait_for_timeout(200)
    assert await page.locator('#mip-preview svg').count() == 1
    await page.locator('#mip-insert').click()
    await page.wait_for_timeout(300)
    assert '\\frac{1}{2}' in await doc_latex(page)
    await page.locator('#equation-editor').click()
    await page.keyboard.press('Control+Shift+M')
    await page.wait_for_timeout(350)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Math Input Panel', modal
    await close_modal(page)


async def check_view_commands(page, driver, shots):
    # Zoom submenu
    await driver.click_path(['View', 'Zoom', '150%'])
    await page.wait_for_timeout(220)
    assert await page.locator('#zoom-label').inner_text() == '150%'
    await driver.click_path(['View', 'Zoom', 'Zoom In'])
    await page.wait_for_timeout(220)
    assert await page.locator('#zoom-label').inner_text() == '160%'
    await driver.click_path(['View', 'Zoom', 'Zoom Out'])
    await page.wait_for_timeout(220)
    assert await page.locator('#zoom-label').inner_text() == '150%'
    await driver.click_path(['View', 'Zoom', 'Reset to 100%'])
    await page.wait_for_timeout(220)
    assert await page.locator('#zoom-label').inner_text() == '100%'
    await driver.open_path(['View', 'Zoom'])
    await driver.click_item('Other…')
    await page.wait_for_timeout(300)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Zoom', modal
    await shot(page, shots, 'dialog-zoom')
    await page.locator('#zoom-other-value').fill('125')
    await page.locator('#zoom-other-apply').click()
    await page.wait_for_timeout(250)
    assert await page.locator('#zoom-label').inner_text() == '125%'
    await driver.click_path(['View', 'Zoom', 'Reset to 100%'])
    await page.wait_for_timeout(200)

    # Show All overlay (thin space gives a visible mark), Show Nesting
    await set_latex(page, 'a\\,b')
    await page.locator('#equation-editor').click()
    assert await page.locator('.eqe-showall-label').count() == 0
    await page.keyboard.press('Control+Shift+Y')
    await page.wait_for_timeout(300)
    assert await page.evaluate('window.Formularly.viewState().showAll') is True
    assert 'show-all' in (await page.locator('#equation-editor').get_attribute('class') or '')
    assert await page.locator('.eqe-showall-label').count() >= 1
    await driver.open_top('View')
    info = await driver.require_item('Show All', 'View menu')
    assert info['checked'] == 'true', info
    await driver.clear_menu()
    await page.keyboard.press('Control+Shift+Y')
    await page.wait_for_timeout(250)
    assert await page.evaluate('window.Formularly.viewState().showAll') is False
    assert await page.locator('.eqe-showall-label').count() == 0

    await page.keyboard.press('Control+Shift+N')
    await page.wait_for_timeout(250)
    assert await page.evaluate('window.Formularly.viewState().showNesting') is True
    assert 'show-nesting' in (await page.locator('#equation-editor').get_attribute('class') or '')
    await driver.click_path(['View', 'Show Nesting'])
    await page.wait_for_timeout(250)
    assert await page.evaluate('window.Formularly.viewState().showNesting') is False
    assert 'show-nesting' not in (await page.locator('#equation-editor').get_attribute('class') or '')

    # Every checkable view part: menu click turns it off, shortcut turns it back on.
    parts = [
        ('symbolPalettes', 'Symbol Palettes', 'Control+Alt+K', '#symbol-palette', None),
        ('templatePalettes', 'Template Palettes', 'Control+Alt+T', '#template-palette', None),
        ('smallBar', 'Small Bar', 'Control+Alt+F', '#classic-toolbar .classic-toolbar > .mt-smallbar', None),
        ('largeTabbedBar', 'Large Tabbed Bar', 'Control+Alt+L', '#classic-toolbar .mt-tabbed', None),
        ('smallTabbedBar', 'Small Tabbed Bar', 'Control+Alt+S', '#classic-toolbar .mt-tab-panel', None),
        ('toolbar', 'Toolbar', 'Control+Alt+B', '[data-view-part="toolbar"]', None),
        ('ruler', 'Ruler', 'Control+Alt+R', '#ruler', None),
    ]
    for key, label, combo, selector, css_class in parts:
        initial = await page.evaluate('window.Formularly.viewState()') 
        assert key in initial
        state_before = initial[key]
        vis_before = await page.locator(selector).first.is_visible()
        await driver.click_path(['View', label])
        await page.wait_for_timeout(280)
        state_mid = (await page.evaluate('window.Formularly.viewState()'))[key]
        assert state_mid is (not state_before), (key, state_before, state_mid)
        vis_mid = await page.locator(selector).first.is_visible()
        assert vis_mid is (not vis_before), (key, vis_before, vis_mid)
        await page.locator('#equation-editor').click()
        await page.keyboard.press(combo)
        await page.wait_for_timeout(300)
        state_after = (await page.evaluate('window.Formularly.viewState()'))[key]
        assert state_after is state_before, (key, state_before, state_after)
        vis_after = await page.locator(selector).first.is_visible()
        assert vis_after is vis_before, (key, vis_before, vis_after)

    # View in Wolfram Alpha
    await set_latex(page, 'a+b')
    before_open = await page.evaluate('window.__opened.length')
    await driver.click_path(['View', 'View in Wolfram Alpha'])
    await page.wait_for_timeout(250)
    opened = await page.evaluate('window.__opened')
    assert len(opened) == before_open + 1
    assert opened[-1]['url'].startswith('https://www.wolframalpha.com/input?i=')
    assert 'a%2Bb' in opened[-1]['url'], opened[-1]

    # Open documents list
    await driver.click_path(['File', 'New'])
    await page.wait_for_timeout(300)
    await set_latex(page, 'z=1')
    docs = await page.evaluate('window.Formularly.documents.list().map(d => ({id: d.id, title: d.title, name: d.name, dirty: d.dirty}))')
    active = await page.evaluate('window.Formularly.documentState().id')
    assert len(docs) >= 2
    other = next(d for d in docs if d['id'] != active)
    await driver.open_top('View')
    labels = await driver.labels()
    assert any(other['title'] in label or (other['name'] and other['name'] in label) for label in labels), (other, labels)
    await driver.click_item(other['title'])
    await page.wait_for_timeout(350)
    assert await page.evaluate('window.Formularly.documentState().id') == other['id']
    assert await page.locator('#doc-title').input_value() == other['title']


FIND_NODE_JS = """
(type) => {
  const walk = n => {
    if (!n || typeof n !== 'object') return null;
    if (n.type === type) return n;
    const kids = [];
    if (Array.isArray(n.children)) kids.push(...n.children);
    if (Array.isArray(n.rows)) for (const r of n.rows) {
      if (Array.isArray(r)) kids.push(...r);
      else if (r && Array.isArray(r.cells)) for (const c of r.cells) kids.push(...c);
    }
    if (Array.isArray(n.slots)) for (const s of n.slots) kids.push(...(s || []));
    for (const k of kids) { const hit = walk(k); if (hit) return hit; }
    return null;
  };
  return walk(window.EquationEditor.api.doc);
}
"""

TEXT_NODES_JS = """
() => {
  const out = [];
  const walk = n => {
    if (!n || typeof n !== 'object') return;
    if (n.type === 'char' || n.type === 'text') out.push({ type: n.type, value: n.value ?? n.text ?? '', role: n.role || null, size: n.size ?? null, color: n.color ?? null });
    if (Array.isArray(n.children)) n.children.forEach(walk);
    if (Array.isArray(n.slots)) n.slots.forEach(s => (s || []).forEach(walk));
    if (Array.isArray(n.rows)) n.rows.forEach(r => {
      if (Array.isArray(r)) r.forEach(walk);
      else if (r && Array.isArray(r.cells)) r.cells.forEach(c => (c || []).forEach(walk));
    });
  };
  walk(window.EquationEditor.api.doc);
  return out;
}
"""

MATRIX_INFO_JS = """
() => {
  const walk = n => {
    if (!n || typeof n !== 'object') return null;
    if (n.type === 'matrix') return n;
    const kids = [];
    if (Array.isArray(n.children)) kids.push(...n.children);
    if (Array.isArray(n.rows)) for (const r of n.rows) {
      if (Array.isArray(r)) kids.push(...r);
      else if (r && Array.isArray(r.cells)) for (const c of r.cells) kids.push(...c);
    }
    if (Array.isArray(n.slots)) for (const s of n.slots) kids.push(...(s || []));
    for (const k of kids) { const hit = walk(k); if (hit) return hit; }
    return null;
  };
  const m = walk(window.EquationEditor.api.doc);
  if (!m) return null;
  return { rows: m.rows.length, cols: Math.max(0, ...m.rows.map(r => (r.cells || []).length)), props: m.props || {}, colAligns: m.colAligns || null };
}
"""


async def find_node(page, type_name):
    return await page.evaluate(FIND_NODE_JS, type_name)


async def text_nodes(page):
    return await page.evaluate(TEXT_NODES_JS)


async def matrix_info(page):
    return await page.evaluate(MATRIX_INFO_JS)


async def find_fence(page):
    return await page.evaluate("""() => {
      const walk = n => {
        if (!n || typeof n !== 'object') return null;
        if (n.type === 'fence' || (n.type === 'template' && n.template === 'fence')) return n;
        const kids = [];
        if (Array.isArray(n.children)) kids.push(...n.children);
        if (Array.isArray(n.slots)) for (const s of n.slots) kids.push(...(s || []));
        if (Array.isArray(n.rows)) for (const r of n.rows) {
          if (Array.isArray(r)) kids.push(...r);
          else if (r && Array.isArray(r.cells)) for (const c of r.cells) kids.push(...c);
        }
        for (const k of kids) { const hit = walk(k); if (hit) return hit; }
        return null;
      };
      return walk(window.EquationEditor.api.doc);
    }""")


async def insert_template(page, spec, fill_rows=None):
    await set_latex(page, '')
    await page.evaluate("(spec) => window.EquationEditor.api.insertTemplate(spec)", spec)
    await page.wait_for_timeout(220)
    if fill_rows is not None:
        await page.evaluate("""(rows) => {
          const pile = window.EquationEditor.api.doc.children.find(n => n.type === 'pile');
          const mk = s => [...s].map(c => ({ type: 'char', value: c, role: c === '=' ? 'relation' : /[0-9]/.test(c) ? 'number' : /[a-z]/.test(c) ? 'variable' : 'symbol' }));
          pile.rows = rows.map(mk);
        }""", fill_rows)
        await page.wait_for_timeout(120)


async def check_format_commands(page, driver, shots):
    # Inline Equation toggle
    await set_latex(page, 'x=1')
    await driver.click_path(['Format', 'Inline Equation'])
    await page.wait_for_timeout(250)
    assert await page.evaluate('window.EquationEditor.api.doc.style') == 'inline'
    assert 'active' in (await page.locator('#style-inline').get_attribute('class') or '')
    await driver.click_path(['Format', 'Inline Equation'])
    await page.wait_for_timeout(250)
    assert await page.evaluate('window.EquationEditor.api.doc.style') == 'display'

    # Colours: menu colours, Other Color, Edit Color Menu
    await set_latex(page, 'x+1')
    await select_all(page)
    await driver.click_path(['Format', 'Color', 'Red'])
    await page.wait_for_timeout(300)
    assert all(n['color'] == '#ff0000' for n in await text_nodes(page))
    await driver.click_path(['Format', 'Color', 'Default colour'])
    await page.wait_for_timeout(300)
    assert all(n['color'] is None for n in await text_nodes(page))
    await driver.open_path(['Format', 'Color'])
    await driver.click_item('Other…')
    await page.wait_for_timeout(350)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Other Color', modal
    await shot(page, shots, 'dialog-other-color')
    await page.locator('#fmt-colour-hex').fill('#123456')
    await page.locator('#fmt-colour-apply').click()
    await page.wait_for_timeout(300)
    assert all(n['color'] == '#123456' for n in await text_nodes(page))
    await driver.open_path(['Format', 'Color'])
    await driver.click_item('Edit Color Menu…')
    await page.wait_for_timeout(350)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Edit Color Menu', modal
    await shot(page, shots, 'dialog-edit-color-menu')
    await page.locator('#fmt-colour-add').click()
    await page.wait_for_timeout(150)
    await page.locator('#fmt-colours-save').click()
    await page.wait_for_timeout(300)
    await driver.open_path(['Format', 'Color'])
    labels = await driver.labels()
    assert any(matches_label(label, 'Custom 1') >= 80 for label in labels), labels
    await driver.clear_menu()

    # Pile alignment (horizontal, at =, at ., vertical) with the cursor inside the pile
    await insert_template(page, {'id': 'pile-check', 'template': 'pile', 'props': {'rows': 2, 'align': 'l'}, 'slots': 2}, ['x=1', 'y=2'])
    pile = await find_node(page, 'pile')
    assert pile and len(pile['rows']) == 2, pile
    for label, expected in [('Align Left', 'l'), ('Align Center', 'c'), ('Align Right', 'r')]:
        await driver.click_path(['Format', label])
        await page.wait_for_timeout(260)
        pile = await find_node(page, 'pile')
        assert pile['props'].get('align') == expected, (label, pile['props'])
    await driver.click_path(['Format', 'Align at ='])
    await page.wait_for_timeout(260)
    pile = await find_node(page, 'pile')
    assert pile['props'].get('align') == 'al' and pile['props'].get('alignAt') == '=', pile['props']
    marks = [n for row in pile['rows'] for n in row if n.get('props', {}).get('alignMark')]
    assert len(marks) >= 2, 'alignment marks were not placed at ='
    await insert_template(page, {'id': 'pile-dot', 'template': 'pile', 'props': {'rows': 2, 'align': 'l'}, 'slots': 2}, ['1.5', '2.5'])
    await driver.click_path(['Format', 'Align at .'])
    await page.wait_for_timeout(260)
    pile = await find_node(page, 'pile')
    assert pile['props'].get('align') == 'al' and pile['props'].get('alignAt') == '.', pile['props']
    for label, expected in [('Align at Top', 'top'), ('Align at Center', 'center'), ('Align at Bottom', 'bottom')]:
        await driver.click_path(['Format', label])
        await page.wait_for_timeout(260)
        pile = await find_node(page, 'pile')
        assert pile['props'].get('vAlign') == expected, (label, pile['props'])

    # Line Spacing dialog applies to the pile at the cursor
    await driver.click_path(['Format', 'Line Spacing…'])
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Line Spacing', modal
    await shot(page, shots, 'dialog-line-spacing')
    await page.locator('#fmt-line-spacing').fill('180')
    await page.locator('#fmt-line-spacing-apply').click()
    await page.wait_for_timeout(300)
    pile = await find_node(page, 'pile')
    assert pile['props'].get('lineSpacing') == 180, pile['props']

    # Fence Alignment dialog applies to the fence containing the cursor
    await insert_template(page, {'id': 'fence-check', 'template': 'fence', 'props': {'left': '(', 'right': ')'}, 'slots': 1})
    fence = await find_fence(page)
    assert fence, 'inserted fence was not found'
    await driver.click_path(['Format', 'Fence Alignment…'])
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Fence Alignment', modal
    await shot(page, shots, 'dialog-fence-alignment')
    await page.locator('input[name="fmt-fence-valign"][value="top"]').check()
    await page.locator('#fmt-fence-apply').click()
    await page.wait_for_timeout(300)
    fence = await find_fence(page)
    assert fence['props'].get('vAlign') == 'top', fence['props']

    # Define Spacing dialog saves the equation preferences
    await driver.click_path(['Format', 'Define Spacing…'])
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Define Spacing', modal
    await shot(page, shots, 'dialog-define-spacing')
    await page.locator('#fmt-sp-LineSpacing').fill('170')
    await page.locator('#fmt-spacing-save').click()
    await page.wait_for_timeout(350)
    saved = await page.evaluate("JSON.parse(localStorage.getItem('eqe.prefs') || '{}').eqp?.spacing?.LineSpacing")
    assert saved == 170, saved

    # Reset Nudge
    await set_latex(page, 'x')
    await page.evaluate("window.EquationEditor.api.doc.children[0].nudge = { dx: 0.1, dy: 0 }")
    await driver.click_path(['Format', 'Reset Nudge'])
    await page.wait_for_timeout(260)
    assert await page.evaluate("window.EquationEditor.api.doc.children[0].nudge ?? null") is None

    # Alignment fallback on an equation without a pile or matrix
    await set_latex(page, 'x=1')
    for label, mode, at in [('Align Left', 'l', None), ('Align Center', 'c', None), ('Align Right', 'r', None), ('Align at =', 'at', '='), ('Align at .', 'at', '.')]:
        await driver.click_path(['Format', label])
        await page.wait_for_timeout(240)
        meta = await page.evaluate("window.EquationEditor.api.doc.metadata?.alignment || null")
        assert meta and meta.get('mode') == mode, (label, meta)
        if at is not None:
            assert meta.get('at') == at, (label, meta)

    # Matrix submenu and operations
    await insert_template(page, {'id': 'mat-check', 'template': 'matrix', 'props': {'rows': 2, 'cols': 2, 'align': 'c', 'fence': 'paren'}, 'slots': 4})
    await driver.open_path(['Format', 'Matrix'])
    await shot(page, shots, 'main-format-matrix')
    labels = await driver.labels()
    for wanted in ['Add Row Above', 'Add Row Below', 'Add Column to Left', 'Add Column to Right', 'Delete Row', 'Delete Column', 'Change Matrix…']:
        assert any(matches_label(label, wanted) >= 80 for label in labels), (wanted, labels)
    await driver.clear_menu()

    info = await matrix_info(page)
    assert (info['rows'], info['cols']) == (2, 2), info
    for label, expected in [('Add Row Below', (3, 2)), ('Add Row Above', (4, 2)), ('Add Column to Right', (4, 3)), ('Add Column to Left', (4, 4)), ('Delete Row', (3, 4)), ('Delete Column', (3, 3))]:
        await driver.click_path(['Format', 'Matrix', label])
        await page.wait_for_timeout(260)
        info = await matrix_info(page)
        assert (info['rows'], info['cols']) == expected, (label, info)

    await driver.click_path(['Format', 'Matrix', 'Change Matrix…'])
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Change Matrix', modal
    await shot(page, shots, 'dialog-change-matrix')
    await page.locator('#fmt-matrix-rows').fill('2')
    await page.locator('#fmt-matrix-cols').fill('2')
    await page.locator('#fmt-matrix-align').select_option('r')
    await page.locator('#fmt-matrix-fence').select_option('bracket')
    await page.locator('#fmt-matrix-apply').click()
    await page.wait_for_timeout(320)
    info = await matrix_info(page)
    assert (info['rows'], info['cols']) == (2, 2), info
    assert info['props'].get('align') == 'r' and info['props'].get('fence') == 'bracket', info['props']
    assert info['colAligns'] == ['r', 'r'], info['colAligns']

    await driver.click_path(['Format', 'Align Center'])
    await page.wait_for_timeout(250)
    info = await matrix_info(page)
    assert info['props'].get('align') == 'c' and info['colAligns'] == ['c', 'c'], info
    await driver.click_path(['Format', 'Align at Bottom'])
    await page.wait_for_timeout(250)
    info = await matrix_info(page)
    assert info['props'].get('vAlign') == 'bottom', info['props']


async def check_style_size_commands(page, driver, shots):
    style_expectations = [
        ('Text', 'text'), ('Function', 'function'), ('Variable', 'variable'), ('Vector-Matrix', 'vector'),
        ('User 1', 'user1'), ('User 2', 'user2'),
    ]
    for label, role in style_expectations:
        await set_latex(page, 'x=1')
        await select_all(page)
        await driver.click_path(['Style', label])
        await page.wait_for_timeout(280)
        nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
        assert nodes and all(n['role'] == role for n in nodes), (label, nodes)

    await set_latex(page, 'x=1')
    await select_all(page)
    await driver.click_path(['Style', 'Text'])
    await page.wait_for_timeout(220)
    await driver.click_path(['Style', 'Math'])
    await page.wait_for_timeout(250)
    nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
    roles = {n['value']: n['role'] for n in nodes}
    assert roles.get('x') == 'variable' and roles.get('=') == 'relation' and roles.get('1') == 'number', nodes

    await set_latex(page, 'a=1')
    await select_all(page)
    await driver.click_path(['Style', 'Greek-Symbol'])
    await page.wait_for_timeout(260)
    nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
    assert nodes and nodes[0]['value'] == '\u03b1', nodes

    # Other Style dialog
    await set_latex(page, 'x')
    await select_all(page)
    await driver.click_path(['Style', 'Other…'])
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Other Style', modal
    await shot(page, shots, 'dialog-other-style')
    await page.locator('#fmt-other-style').select_option('blackboard')
    await page.locator('#fmt-other-style-apply').click()
    await page.wait_for_timeout(280)
    nodes = await text_nodes(page)
    assert nodes and nodes[0]['role'] == 'blackboard', nodes

    # Define Styles dialog persists the style fonts
    await driver.click_path(['Style', 'Define…'])
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Define Styles', modal
    await shot(page, shots, 'dialog-define-styles')
    # Simple and Advanced views: fonts, Bold and Italic boxes live in Advanced.
    await page.locator('#fmt-styles-view-advanced').click()
    await page.wait_for_timeout(120)
    assert await page.locator('#fmt-style-Text-bold').count() == 1
    await page.locator('#fmt-style-Text').fill('Latin Modern Math')
    await page.locator('#fmt-styles-save').click()
    await page.wait_for_timeout(350)
    saved = await page.evaluate("JSON.parse(localStorage.getItem('eqe.prefs') || '{}').eqp?.styles?.Text")
    assert saved == 'Latin Modern Math', saved

    # Size commands
    size_expectations = [
        ('Subscript', 'sub'), ('Sub-Subscript', 'subsub'), ('Symbol', 'symbol'),
        ('Sub-Symbol', 'subsymbol'), ('User 1', 'user1'), ('User 2', 'user2'),
    ]
    for label, size_id in size_expectations:
        await set_latex(page, 'x+1')
        await select_all(page)
        await driver.click_path(['Size', label])
        await page.wait_for_timeout(280)
        nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
        assert nodes and all(n['size'] == size_id for n in nodes), (label, nodes)
    await set_latex(page, 'x+1')
    await select_all(page)
    await driver.click_path(['Size', 'Subscript'])
    await page.wait_for_timeout(220)
    await driver.click_path(['Size', 'Full'])
    await page.wait_for_timeout(250)
    nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
    assert all(n['size'] is None for n in nodes), nodes

    # Other Size dialog
    await set_latex(page, 'x+1')
    await select_all(page)
    await driver.click_path(['Size', 'Other…'])
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Other Size', modal
    await shot(page, shots, 'dialog-other-size')
    await page.locator('#fmt-other-size-pct').fill('120')
    await page.locator('#fmt-other-size-apply').click()
    await page.wait_for_timeout(300)
    nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
    assert nodes and all(n['size'] == {'pct': 120} for n in nodes), nodes

    # Smaller / Larger shortcuts and menu commands, Reset
    await set_latex(page, 'x+1')
    await select_all(page)
    await page.keyboard.press('Control+Semicolon')
    await page.wait_for_timeout(280)
    nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
    assert nodes and all(isinstance(n['size'], dict) and n['size']['pct'] < 100 for n in nodes), nodes
    small_pct = nodes[0]['size']['pct']
    await page.keyboard.press('Control+Shift+Semicolon')
    await page.wait_for_timeout(280)
    nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
    assert nodes and all(n['size'] is None or (isinstance(n['size'], dict) and n['size']['pct'] > small_pct) for n in nodes), nodes
    await page.keyboard.press('Control+Shift+Semicolon')
    await page.wait_for_timeout(280)
    nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
    assert nodes and all(isinstance(n['size'], dict) and n['size']['pct'] > 100 for n in nodes), nodes
    await driver.click_path(['Size', 'Reset Smaller/Larger'])
    await page.wait_for_timeout(250)
    nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
    assert all(n['size'] is None for n in nodes), nodes
    await driver.click_path(['Size', 'Smaller'])
    await page.wait_for_timeout(250)
    nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
    assert all(isinstance(n['size'], dict) and n['size']['pct'] < 100 for n in nodes), nodes
    await driver.click_path(['Size', 'Larger'])
    await page.wait_for_timeout(250)
    nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
    assert all(n['size'] is None for n in nodes), nodes
    await driver.click_path(['Size', 'Larger'])
    await page.wait_for_timeout(250)
    nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
    assert all(isinstance(n['size'], dict) and n['size']['pct'] > 100 for n in nodes), nodes
    await driver.click_path(['Size', 'Reset Smaller/Larger'])
    await page.wait_for_timeout(250)

    # Define Sizes dialog
    await driver.click_path(['Size', 'Define…'])
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Define Sizes', modal
    await shot(page, shots, 'dialog-define-sizes')
    await page.locator('#fmt-size-Full').fill('14')
    await page.locator('#fmt-size-Script').fill('65')
    await page.locator('#fmt-size-SmallLargeIncr').fill('2')
    await page.locator('#fmt-sizes-save').click()
    await page.wait_for_timeout(350)
    sizes = await page.evaluate("JSON.parse(localStorage.getItem('eqe.prefs') || '{}').eqp?.sizes")
    assert sizes['Full']['value'] == 14 and sizes['Script']['value'] == 65 and sizes['SmallLargeIncr']['value'] == 2, sizes
    await driver.click_path(['Size', 'Define…'])
    await page.wait_for_timeout(320)
    assert await page.locator('#fmt-size-Full').input_value() == '14'
    assert await page.locator('#fmt-size-Script').input_value() == '65'
    assert await page.locator('#fmt-size-SmallLargeIncr').input_value() == '2'
    await page.locator('#fmt-sizes-defaults').click()
    await page.wait_for_timeout(150)
    await page.locator('#fmt-sizes-save').click()
    await page.wait_for_timeout(300)


async def check_file_picker(page, driver, shots):
    await page.reload(wait_until='load')
    await page.wait_for_timeout(900)
    await set_latex(page, 'x=1')

    # Save As through File System Access
    await page.evaluate("window.__picker.name = 'My Saved Equation.eqe'")
    await driver.click_path(['File', 'Save As…'])
    await page.wait_for_timeout(450)
    picker = await page.evaluate('({ calls: window.__picker.calls, chunks: window.__picker.chunks, closed: window.__picker.closed })')
    assert len(picker['calls']) == 1, picker['calls']
    assert picker['calls'][0]['suggestedName'].endswith('.eqe'), picker['calls']
    assert len(picker['chunks']) == 1 and picker['closed'] == 1, picker
    payload = json.loads(picker['chunks'][0])
    assert payload['format'] == 'equation-editor' and payload['version'] == 1
    assert isinstance(payload['ast'], dict) and payload['ast'].get('children')
    assert 'x=1' in payload['latex'], payload['latex']
    state = await page.evaluate('window.Formularly.documentState()')
    assert state['name'] == 'My Saved Equation.eqe', state
    assert state['dirty'] is False and state['method'] == 'fs-access' and state['hasHandle'], state
    assert (await page.locator('#save-state').inner_text()).startswith('Saved')
    await shot(page, shots, 'main-saved-as-picker')

    # Editing marks the document dirty; Ctrl+S writes through the same handle.
    await set_latex(page, 'x=2')
    state = await page.evaluate('window.Formularly.documentState()')
    assert state['dirty'] is True, state
    assert 'Unsaved changes' in await page.locator('#save-state').inner_text()
    calls_before = await page.evaluate('window.__picker.calls.length')
    chunks_before = await page.evaluate('window.__picker.chunks.length')
    await page.locator('#equation-editor').click()
    await page.keyboard.press('Control+S')
    await page.wait_for_timeout(450)
    assert await page.evaluate('window.__picker.calls.length') == calls_before, 'Ctrl+S should not open a dialog for a saved document'
    chunks = await page.evaluate('window.__picker.chunks')
    assert len(chunks) == chunks_before + 1
    assert 'x=2' in json.loads(chunks[-1])['latex']
    assert (await page.evaluate('window.Formularly.documentState()'))['dirty'] is False

    # Save As cancelled keeps the document unchanged.
    await page.evaluate("window.__picker.cancel = true; window.__picker.name = 'Cancelled.eqe'")
    chunks_before = await page.evaluate('window.__picker.chunks.length')
    await driver.click_path(['File', 'Save As…'])
    await page.wait_for_timeout(400)
    assert await page.evaluate('window.__picker.chunks.length') == chunks_before
    state = await page.evaluate('window.Formularly.documentState()')
    assert state['name'] == 'My Saved Equation.eqe', state
    assert any('Save cancelled' in text for text in await toast_texts(page))
    await page.evaluate('window.__picker.cancel = false')

    # New through shortcut and menu; Close returns to the remaining open document.
    await page.reload(wait_until='load')
    await page.wait_for_timeout(900)
    await set_latex(page, 'q=1')
    first_id = (await page.evaluate('window.Formularly.documentState()'))['id']
    await page.locator('#equation-editor').click()
    await page.keyboard.press('Control+N')
    await page.wait_for_timeout(350)
    state = await page.evaluate('window.Formularly.documentState()')
    assert state['id'] != first_id and state['title'] == 'Untitled equation' and state['dirty'] is False, state
    assert await doc_latex(page) == ''
    await set_latex(page, 'q2=2')
    second_id = (await page.evaluate('window.Formularly.documentState()'))['id']
    await driver.click_path(['File', 'New'])
    await page.wait_for_timeout(300)
    assert await doc_latex(page) == ''
    assert (await page.evaluate('window.Formularly.documentState()'))['id'] not in (first_id, second_id)
    await driver.click_path(['File', 'Close'])
    await page.wait_for_timeout(350)
    state = await page.evaluate('window.Formularly.documentState()')
    assert state['id'] == second_id and await doc_latex(page) == 'q2=2', state

    # Close with unsaved changes asks Save / Don't Save / Cancel.
    await page.reload(wait_until='load')
    await page.wait_for_timeout(900)
    await set_latex(page, 'd=1')
    doc_id = (await page.evaluate('window.Formularly.documentState()'))['id']
    await driver.click_path(['File', 'Close'])
    await page.wait_for_timeout(300)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Save changes?', modal
    await shot(page, shots, 'dialog-save-changes')
    await page.locator('#unsaved-cancel').click()
    await page.wait_for_timeout(250)
    state = await page.evaluate('window.Formularly.documentState()')
    assert state['id'] == doc_id and state['dirty'] is True and await doc_latex(page) == 'd=1'
    await driver.click_path(['File', 'Close'])
    await page.wait_for_timeout(300)
    await page.locator('#unsaved-discard').click()
    await page.wait_for_timeout(350)
    state = await page.evaluate('window.Formularly.documentState()')
    assert state['title'] == 'Untitled equation' and state['dirty'] is False and await doc_latex(page) == ''

    await page.evaluate("window.__picker.name = 'Closed Saved.eqe'")
    await set_latex(page, 's=1')
    chunks_before = await page.evaluate('window.__picker.chunks.length')
    await driver.click_path(['File', 'Close'])
    await page.wait_for_timeout(300)
    await page.locator('#unsaved-save').click()
    await page.wait_for_timeout(650)
    chunks = await page.evaluate('window.__picker.chunks')
    assert len(chunks) == chunks_before + 1, 'Save in the close question should save the document'
    assert 's=1' in json.loads(chunks[-1])['latex']
    state = await page.evaluate('window.Formularly.documentState()')
    assert state['title'] == 'Untitled equation' and await doc_latex(page) == ''

    # Print through menu and Ctrl+P
    await page.evaluate('window.__printed = 0')
    await driver.click_path(['File', 'Print…'])
    await page.wait_for_timeout(250)
    assert await page.evaluate('window.__printed') == 1
    await page.locator('#equation-editor').click()
    await page.keyboard.press('Control+P')
    await page.wait_for_timeout(250)
    assert await page.evaluate('window.__printed') == 2

    # Exit through Alt+F4 and the menu; a plain page cannot close itself and says so.
    await page.keyboard.press('Alt+F4')
    await page.wait_for_timeout(450)
    assert await page.evaluate('window.__closed') == 1
    assert any('does not allow a page to close itself' in text for text in await toast_texts(page)), await toast_texts(page)
    await driver.click_path(['File', 'Exit'])
    await page.wait_for_timeout(450)
    assert await page.evaluate('window.__closed') == 2


async def check_preferences(page, driver, shots, tmpdir):
    # Cut and Copy Preferences
    await driver.click_path(['Preferences', 'Cut and Copy Preferences…'])
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Cut and Copy Preferences', modal
    await shot(page, shots, 'dialog-cut-copy-preferences')
    options = await page.evaluate("[...document.querySelector('#fmt-copy-format').options].map(o => o.value)")
    chosen = next((value for value in options if value != 'latex'), options[0])
    await page.locator('#fmt-copy-format').select_option(chosen)
    if await page.locator('#fmt-copy-picture').is_checked():
        await page.locator('#fmt-copy-picture').uncheck()
    await page.locator('#fmt-copy-save').click()
    await page.wait_for_timeout(300)
    copy_prefs = await page.evaluate("JSON.parse(localStorage.getItem('eqe.prefs') || '{}').copy")
    assert copy_prefs['textFormat'] == chosen and copy_prefs['includePicture'] is False, copy_prefs

    # Web and GIF Preferences
    await driver.click_path(['Preferences', 'Web and GIF Preferences…'])
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Web and GIF Preferences', modal
    await shot(page, shots, 'dialog-web-gif-preferences')
    await page.locator('#fmt-web-scale').fill('3')
    if await page.locator('#fmt-web-transparent').is_checked():
        await page.locator('#fmt-web-transparent').uncheck()
    await page.locator('#fmt-web-save').click()
    await page.wait_for_timeout(300)
    web_prefs = await page.evaluate("JSON.parse(localStorage.getItem('eqe.prefs') || '{}').web")
    assert web_prefs['pngScale'] == 3 and web_prefs['transparent'] is False, web_prefs

    # Functions Recognized
    await set_latex(page, 'myfunc')
    await driver.click_path(['Preferences', 'Functions Recognized…'])
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Functions Recognized', modal
    await shot(page, shots, 'dialog-functions-recognized')
    await page.locator('#fmt-functions').fill('myfunc\nsin\ncos')
    await page.locator('#fmt-functions-apply-now').check()
    await page.locator('#fmt-functions-save').click()
    await page.wait_for_timeout(400)
    nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
    assert nodes and all(n['role'] == 'function' for n in nodes), nodes
    functions = await page.evaluate("JSON.parse(localStorage.getItem('eqe.prefs') || '{}').functions")
    assert 'myfunc' in functions, functions

    # Workspace Preferences
    await driver.click_path(['Preferences', 'Workspace Preferences…'])
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Workspace Preferences', modal
    await shot(page, shots, 'dialog-workspace-preferences')
    await page.locator('#fmt-pref-theme').select_option('dark')
    await page.locator('#fmt-pref-baseFontSize').fill('40')
    await page.locator('#fmt-pref-save').click()
    await page.wait_for_timeout(350)
    assert await page.evaluate('document.documentElement.dataset.theme') == 'dark'
    assert (await page.locator('#status-size').inner_text()).startswith('40px')
    stored = await page.evaluate("JSON.parse(localStorage.getItem('eqe.prefs') || '{}')")
    assert stored['theme'] == 'dark' and stored['baseFontSize'] == 40, stored
    await driver.click_path(['Preferences', 'Workspace Preferences…'])
    await page.wait_for_timeout(300)
    await page.locator('#fmt-pref-theme').select_option('light')
    await page.locator('#fmt-pref-baseFontSize').fill('32')
    await page.locator('#fmt-pref-save').click()
    await page.wait_for_timeout(300)

    # Object Editing Preferences
    await driver.click_path(['Preferences', 'Object Editing Preferences…'])
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Object Editing Preferences', modal
    await shot(page, shots, 'dialog-object-editing-preferences')
    await page.locator('#fmt-obj-openMode').select_option('window')
    await page.locator('#fmt-obj-save').click()
    await page.wait_for_timeout(350)
    assert not await page.locator('#modal-backdrop').is_visible(), 'Object editing preferences should close after saving'
    await driver.click_path(['Preferences', 'Object Editing Preferences…'])
    await page.wait_for_timeout(300)
    assert await page.locator('#fmt-obj-openMode').input_value() == 'window', 'Object editing preference was not stored'
    await close_modal(page)

    # Customize Keyboard opens the shortcut editor
    await driver.click_path(['Preferences', 'Customize Keyboard…'])
    await page.wait_for_timeout(350)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Keyboard shortcuts', modal
    assert await page.locator('[data-shortcut-id]').count() >= 40
    await shot(page, shots, 'dialog-customize-keyboard')
    await close_modal(page)

    # Equation Preferences: save for new equations, save to file, factory, load file, load new
    await driver.click_path(['Format', 'Define Spacing…'])
    await page.wait_for_timeout(300)
    await page.locator('#fmt-sp-LineSpacing').fill('180')
    await page.locator('#fmt-spacing-save').click()
    await page.wait_for_timeout(300)
    await driver.open_path(['Preferences', 'Equation Preferences'])
    await driver.click_item('Save to Preferences for New Equations')
    await page.wait_for_timeout(350)
    new_eqp = await page.evaluate("JSON.parse(localStorage.getItem('eqe.prefs') || '{}').newEqp")
    assert new_eqp['spacing']['LineSpacing'] == 180, new_eqp.get('spacing')

    await page.evaluate("window.__picker.name = 'my-preferences.eqp'")
    calls_before = await page.evaluate('window.__picker.calls.length')
    chunks_before = await page.evaluate('window.__picker.chunks.length')
    await driver.open_path(['Preferences', 'Equation Preferences'])
    await driver.click_item('Save to File…')
    await page.wait_for_timeout(550)
    assert await page.evaluate('window.__picker.calls.length') == calls_before + 1
    chunks = await page.evaluate('window.__picker.chunks')
    assert len(chunks) == chunks_before + 1
    eqp_text = chunks[-1]
    assert len(eqp_text) > 100, eqp_text[:80]
    eqp_file = tmpdir / 'prefs.eqp'
    eqp_file.write_text(eqp_text, encoding='utf-8')

    await driver.open_path(['Preferences', 'Equation Preferences'])
    await driver.click_item('Load from Factory Settings…')
    await page.wait_for_timeout(350)
    await driver.click_path(['Format', 'Define Spacing…'])
    await page.wait_for_timeout(300)
    assert await page.locator('#fmt-sp-LineSpacing').input_value() == '150'
    await close_modal(page)

    await driver.open_path(['Preferences', 'Equation Preferences'])
    await driver.click_item('Load from File…')
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Load Equation Preferences', modal
    await shot(page, shots, 'dialog-load-equation-preferences')
    await page.locator('#fmt-eqp-file').set_input_files(str(eqp_file))
    await page.wait_for_timeout(550)
    status = await page.locator('#fmt-eqp-status').inner_text()
    assert 'Loaded prefs.eqp' in status, status
    await close_modal(page)
    await driver.click_path(['Format', 'Define Spacing…'])
    await page.wait_for_timeout(300)
    assert await page.locator('#fmt-sp-LineSpacing').input_value() == '180'
    await close_modal(page)

    await driver.open_path(['Preferences', 'Equation Preferences'])
    await driver.click_item('Load from Factory Settings…')
    await page.wait_for_timeout(300)
    await driver.open_path(['Preferences', 'Equation Preferences'])
    await driver.click_item('Load from Preferences for New Equations')
    await page.wait_for_timeout(350)
    await driver.click_path(['Format', 'Define Spacing…'])
    await page.wait_for_timeout(300)
    assert await page.locator('#fmt-sp-LineSpacing').input_value() == '180'
    await close_modal(page)


async def run_bridge_checks(browser, base, shots, tmpdir):
    ctx, page, errors, console_errors = await open_page(browser, base, [WIN_MOCKS, BRIDGE_INIT])
    driver = MenuDriver(page)
    target = str(tmpdir / 'Bridge Equation.eqe')
    await page.evaluate("(path) => { window.__bridge.savePath = path; }", target)

    # Native Save As: dialog receives contents, writeFile writes the chosen path.
    await driver.click_path(['File', 'Save As…'])
    await page.wait_for_timeout(450)
    calls = await page.evaluate('window.__bridge.calls')
    methods = [c['method'] for c in calls]
    assert methods[:2] == ['saveFileDialog', 'writeFile'], methods
    save_call = calls[0]
    assert save_call['suggestedName'].endswith('.eqe'), save_call
    assert save_call['title'] == 'Save equation as', save_call
    payload = json.loads(save_call['contents'])
    assert payload['format'] == 'equation-editor' and isinstance(payload['ast'], dict)
    written = await page.evaluate('window.__bridge.written')
    assert written['path'] == target and written['contents'] == save_call['contents']
    state = await page.evaluate('window.Formularly.documentState()')
    assert state['path'] == target and state['name'] == 'Bridge Equation.eqe', state
    assert state['method'] == 'native' and state['dirty'] is False, state

    # Ctrl+S on a saved native document writes directly without another dialog.
    await set_latex(page, 'y=2')
    await page.locator('#equation-editor').click()
    await page.keyboard.press('Control+S')
    await page.wait_for_timeout(400)
    calls = await page.evaluate('window.__bridge.calls')
    assert sum(1 for c in calls if c['method'] == 'saveFileDialog') == 1
    writes = [c for c in calls if c['method'] == 'writeFile']
    assert len(writes) == 2 and 'y=2' in json.loads(writes[-1]['contents'])['latex']
    assert (await page.evaluate('window.Formularly.documentState()'))['dirty'] is False

    # When the bridge wrote the file itself (written: true) no writeFile call is made.
    await page.evaluate("(path) => { window.__bridge.saveWritten = true; window.__bridge.savePath = path; }", str(tmpdir / 'Written Directly.eqe'))
    writes_before = await page.evaluate('window.__bridge.calls.filter(c => c.method === "writeFile").length')
    await driver.click_path(['File', 'Save As…'])
    await page.wait_for_timeout(400)
    calls = await page.evaluate('window.__bridge.calls')
    assert sum(1 for c in calls if c['method'] == 'saveFileDialog') == 2
    assert sum(1 for c in calls if c['method'] == 'writeFile') == writes_before
    state = await page.evaluate('window.Formularly.documentState()')
    assert state['path'] == str(tmpdir / 'Written Directly.eqe'), state
    await page.evaluate('window.__bridge.saveWritten = false')

    # Native Save As cancelled
    await page.evaluate('window.__bridge.saveCanceled = true')
    dialog_calls_before = await page.evaluate('window.__bridge.calls.filter(c => c.method === "saveFileDialog").length')
    await driver.click_path(['File', 'Save As…'])
    await page.wait_for_timeout(350)
    assert await page.evaluate('window.__bridge.calls.filter(c => c.method === "saveFileDialog").length') == dialog_calls_before + 1
    assert any('Save cancelled' in text for text in await toast_texts(page))
    assert (await page.evaluate('window.Formularly.documentState()'))['path'] == str(tmpdir / 'Written Directly.eqe')
    await page.evaluate('window.__bridge.saveCanceled = false')

    # Native Open reads the chosen file.
    native_payload = {
        'format': 'equation-editor', 'version': 1, 'title': 'Opened Native', 'latex': 'x=2',
        'ast': {'version': 1, 'type': 'math', 'style': 'display', 'children': [
            {'type': 'char', 'value': 'x', 'role': 'variable'},
            {'type': 'char', 'value': '=', 'role': 'relation'},
            {'type': 'char', 'value': '2', 'role': 'number'},
        ]}, 'description': '', 'preferences': {},
    }
    open_path = str(tmpdir / 'Opened Native.eqe')
    await page.evaluate("(args) => { window.__bridge.openPath = args.path; window.__bridge.openContents = args.text; }", {'path': open_path, 'text': json.dumps(native_payload)})
    await driver.click_path(['File', 'Open…'])
    await page.wait_for_timeout(500)
    state = await page.evaluate('window.Formularly.documentState()')
    assert state['name'] == 'Opened Native.eqe' and state['path'] == open_path, state
    assert state['title'] == 'Opened Native' and await doc_latex(page) == 'x=2', state
    assert any(c['method'] == 'readFile' for c in await page.evaluate('window.__bridge.calls'))

    # Native Math Input Panel returns an expression that is inserted.
    await page.evaluate("window.__bridge.mathInput = '\\\\frac{3}{4}'")
    await driver.click_path(['Edit', 'Open Math Input Panel…'])
    await page.wait_for_timeout(450)
    assert await page.evaluate('window.__bridge.mathInputCalls') == 1
    assert '\\frac{3}{4}' in await doc_latex(page), await doc_latex(page)

    # Native print and exit
    await page.evaluate('window.__printed = 0')
    await driver.click_path(['File', 'Print…'])
    await page.wait_for_timeout(250)
    assert await page.evaluate('window.__bridge.print') == 1
    assert await page.evaluate('window.__printed') == 0
    await driver.click_path(['File', 'Exit'])
    await page.wait_for_timeout(350)
    if await page.locator('#modal-backdrop').is_visible():
        modal = await modal_info(page)
        assert modal and modal['title'] == 'Save changes?', modal
        await page.locator('#unsaved-discard').click()
        await page.wait_for_timeout(400)
    assert await page.evaluate('window.__bridge.exit') == 1
    assert await page.evaluate('window.__closed') == 0

    # Equation preferences saved to a native file through the bridge
    await page.evaluate("(path) => { window.__bridge.savePath = path; }", str(tmpdir / 'Native Prefs.eqp'))
    calls_before = await page.evaluate('window.__bridge.calls.length')
    await driver.open_path(['Preferences', 'Equation Preferences'])
    await driver.click_item('Save to File…')
    await page.wait_for_timeout(500)
    calls = await page.evaluate('window.__bridge.calls')
    new_calls = calls[calls_before:]
    save_calls = [c for c in new_calls if c['method'] == 'saveFileDialog']
    write_calls = [c for c in new_calls if c['method'] == 'writeFile']
    assert save_calls and save_calls[-1]['suggestedName'].endswith('.eqp'), new_calls
    assert save_calls[-1]['contents'], 'preference file content was empty'
    assert write_calls and write_calls[-1]['path'] == str(tmpdir / 'Native Prefs.eqp')

    check_clean(errors, console_errors)
    await ctx.close()


async def run_plain_checks(browser, base, shots, tmpdir):
    # A browser without the native bridge or File System Access falls back to a download.
    ctx, page, errors, console_errors = await open_page(browser, base, [WIN_MOCKS, 'window.showSaveFilePicker = undefined;'])
    driver = MenuDriver(page)
    async with page.expect_download() as download_info:
        await driver.click_path(['File', 'Save As…'])
    download = await download_info.value
    assert download.suggested_filename.endswith('.eqe'), download.suggested_filename
    path = tmpdir / 'downloaded.eqe'
    await download.save_as(str(path))
    payload = json.loads(path.read_text(encoding='utf-8'))
    assert payload['format'] == 'equation-editor' and isinstance(payload['ast'], dict)
    await page.wait_for_timeout(350)
    state = await page.evaluate('window.Formularly.documentState()')
    assert state['method'] == 'download' and state['dirty'] is False, state
    assert any('Downloads folder' in text or 'does not provide a save dialog' in text for text in await toast_texts(page)), await toast_texts(page)

    # Open through the file chooser
    opened = {
        'format': 'equation-editor', 'version': 1, 'title': 'Opened via chooser', 'latex': 'a=1',
        'ast': {'version': 1, 'type': 'math', 'style': 'display', 'children': [
            {'type': 'char', 'value': 'a', 'role': 'variable'},
            {'type': 'char', 'value': '=', 'role': 'relation'},
            {'type': 'char', 'value': '1', 'role': 'number'},
        ]}, 'description': '', 'preferences': {},
    }
    chooser_file = tmpdir / 'Opened via chooser.eqe'
    chooser_file.write_text(json.dumps(opened), encoding='utf-8')
    async with page.expect_file_chooser() as chooser_info:
        await driver.click_path(['File', 'Open…'])
    chooser = await chooser_info.value
    await chooser.set_files(str(chooser_file))
    await page.wait_for_timeout(600)
    state = await page.evaluate('window.Formularly.documentState()')
    assert state['name'] == 'Opened via chooser.eqe' and state['title'] == 'Opened via chooser', state
    assert await doc_latex(page) == 'a=1', await doc_latex(page)

    # Print through Ctrl+P and the menu
    await page.evaluate('window.__printed = 0')
    await page.locator('#equation-editor').click()
    await page.keyboard.press('Control+P')
    await page.wait_for_timeout(250)
    assert await page.evaluate('window.__printed') == 1
    await driver.click_path(['File', 'Print…'])
    await page.wait_for_timeout(250)
    assert await page.evaluate('window.__printed') == 2

    # Exit reports that a page cannot close itself when there is no native shell
    await driver.click_path(['File', 'Exit'])
    await page.wait_for_timeout(450)
    assert await page.evaluate('window.__closed') == 1
    assert any('does not allow a page to close itself' in text for text in await toast_texts(page)), await toast_texts(page)

    check_clean(errors, console_errors)
    await ctx.close()


async def run_focus_checks(browser, base, shots):
    ctx, page, errors, console_errors = await open_page(browser, base, [WIN_MOCKS, PICKER_INIT], query='?focus=equation')
    driver = MenuDriver(page)
    assert await page.locator('#menubar').is_visible(), 'menu bar is hidden in the equation editor focus window'
    assert not await page.locator('.topbar').is_visible()
    assert not await page.locator('.palette-panel').is_visible(), 'the palette sidebar is hidden by default to give the editor room'
    assert await page.locator('.live-latex-card').is_visible()
    assert not await page.locator('#context-panel').is_visible()
    assert await page.locator('#equation-editor').is_visible()
    assert await driver.top_names() == TOP_MENUS

    await check_menu_structure(page, driver, shots, 'focus')
    await check_submenus(page, driver, shots, 'focus')
    await driver.click_path(['Edit', 'Clear'])
    await page.wait_for_timeout(250)
    await page.evaluate("window.EquationEditor.api.insertTemplate({ id: 'mat-focus', template: 'matrix', props: { rows: 2, cols: 2, align: 'c', fence: 'paren' }, slots: 4 })")
    await page.wait_for_timeout(250)
    await driver.open_path(['Format', 'Matrix'])
    await shot(page, shots, 'focus-format-matrix')
    labels = await driver.labels()
    assert any(matches_label(label, 'Change Matrix…') >= 80 for label in labels), labels
    await driver.clear_menu()
    await driver.click_path(['Edit', 'Clear'])
    await page.wait_for_timeout(250)

    # Editing, style, size, format and view commands in the focus window
    await page.locator('#equation-editor').click()
    await page.keyboard.type('x=1')
    await page.wait_for_timeout(280)
    assert await page.evaluate('window.EquationEditor.api.latex') == 'x=1'
    await page.keyboard.press('Control+Z')
    await page.wait_for_timeout(220)
    assert await page.evaluate('window.EquationEditor.api.latex') != 'x=1'
    await page.keyboard.press('Control+Y')
    await page.wait_for_timeout(220)
    assert await page.evaluate('window.EquationEditor.api.latex') == 'x=1'
    await page.keyboard.press('Control+A')
    await page.wait_for_timeout(180)
    assert await page.locator('.eqe-selection-rect').count() >= 1
    await driver.click_path(['Style', 'Text'])
    await page.wait_for_timeout(250)
    nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
    assert nodes and all(n['role'] == 'text' for n in nodes), nodes
    await driver.click_path(['Style', 'Math'])
    await page.wait_for_timeout(220)
    await select_all(page)
    await driver.click_path(['Size', 'Subscript'])
    await page.wait_for_timeout(250)
    nodes = [n for n in await text_nodes(page) if n['type'] == 'char']
    assert nodes and all(n['size'] == 'sub' for n in nodes), nodes
    await driver.click_path(['Size', 'Full'])
    await page.wait_for_timeout(220)
    await select_all(page)
    await driver.click_path(['Format', 'Color', 'Red'])
    await page.wait_for_timeout(280)
    assert all(n['color'] == '#ff0000' for n in await text_nodes(page))
    await driver.click_path(['Format', 'Inline Equation'])
    await page.wait_for_timeout(250)
    assert await page.evaluate('window.EquationEditor.api.doc.style') == 'inline'
    await driver.click_path(['Format', 'Inline Equation'])
    await page.wait_for_timeout(220)
    await driver.click_path(['Format', 'Align Center'])
    await page.wait_for_timeout(250)
    assert (await page.evaluate("window.EquationEditor.api.doc.metadata?.alignment?.mode")) == 'c'

    await driver.click_path(['View', 'Toolbar'])
    await page.wait_for_timeout(280)
    assert not await page.locator('[data-view-part="toolbar"]').first.is_visible()
    await page.locator('#equation-editor').click()
    await page.keyboard.press('Control+Alt+B')
    await page.wait_for_timeout(280)
    assert await page.locator('[data-view-part="toolbar"]').first.is_visible()
    await driver.click_path(['View', 'Zoom', '150%'])
    await page.wait_for_timeout(220)
    assert await page.locator('#zoom-label').inner_text() == '150%'
    await driver.click_path(['View', 'Zoom', 'Reset to 100%'])
    await page.wait_for_timeout(200)

    # Clipboard, symbol dialog and math input panel in the focus window
    await driver.click_path(['Edit', 'Clear'])
    await page.wait_for_timeout(220)
    await page.locator('#equation-editor').click()
    await page.keyboard.type('a+b')
    await page.wait_for_timeout(280)
    await page.keyboard.press('Control+A')
    await page.wait_for_timeout(150)
    await page.keyboard.press('Control+C')
    await page.wait_for_timeout(280)
    assert await page.evaluate(CLIPBOARD_HAS, 'a+b'), 'the equation is on the clipboard'
    await driver.click_path(['Edit', 'Clear'])
    await page.wait_for_timeout(250)
    assert await page.evaluate('window.EquationEditor.api.latex') == ''
    await page.locator('#equation-editor').click()
    await page.keyboard.press('Control+V')
    await page.wait_for_timeout(380)
    assert await page.evaluate('window.EquationEditor.api.latex') == 'a+b'

    await driver.click_path(['Edit', 'Insert Symbol…'])
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Insert Symbol', modal
    await page.locator('#insert-symbol-view').select_option('description')
    await page.locator('#insert-symbol-description').fill('pi')
    await page.wait_for_timeout(300)
    symbol = await page.locator('#insert-symbol-grid [data-symbol]').first.get_attribute('data-symbol')
    await page.locator('#insert-symbol-grid [data-symbol]').first.click()
    await page.locator('[data-symbol-action="insert"]').click()
    await page.wait_for_timeout(280)
    after_symbol = await page.evaluate('window.EquationEditor.api.latex')
    assert symbol and (symbol in after_symbol or '\\pi' in after_symbol), (symbol, after_symbol)
    await page.locator('[data-symbol-action="close"]').click()
    await page.wait_for_timeout(200)

    await page.locator('#equation-editor').click()
    await page.keyboard.press('Control+Shift+M')
    await page.wait_for_timeout(350)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Math Input Panel', modal
    await page.locator('#mip-text').fill('\\sqrt{2}')
    await page.locator('#mip-insert').click()
    await page.wait_for_timeout(300)
    assert '\\sqrt{2}' in await page.evaluate('window.EquationEditor.api.latex')

    # Print, Save As and Help in the focus window
    await page.evaluate('window.__printed = 0')
    await driver.click_path(['File', 'Print…'])
    await page.wait_for_timeout(250)
    assert await page.evaluate('window.__printed') == 1

    await page.evaluate("window.__picker.name = 'Focus Saved.eqe'")
    await driver.click_path(['File', 'Save As…'])
    await page.wait_for_timeout(450)
    chunks = await page.evaluate('window.__picker.chunks')
    assert chunks and json.loads(chunks[-1])['format'] == 'equation-editor'
    state = await page.evaluate('window.Formularly.documentState()')
    assert state['name'] == 'Focus Saved.eqe' and state['dirty'] is False, state
    await shot(page, shots, 'focus-saved')
    await page.locator('#equation-editor').click()
    await page.keyboard.press('Control+P')
    await page.wait_for_timeout(250)
    assert await page.evaluate('window.__printed') == 2
    await page.keyboard.type('+1')
    await page.wait_for_timeout(250)
    assert (await page.evaluate('window.Formularly.documentState()'))['dirty'] is True
    chunks_before = await page.evaluate('window.__picker.chunks.length')
    await page.keyboard.press('Control+S')
    await page.wait_for_timeout(450)
    assert await page.evaluate('window.__picker.chunks.length') == chunks_before + 1
    assert (await page.evaluate('window.Formularly.documentState()'))['dirty'] is False

    await driver.click_path(['Help', 'About Formularly'])
    await page.wait_for_timeout(300)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'About Formularly', modal
    await shot(page, shots, 'focus-dialog-about')
    await close_modal(page)

    await driver.click_path(['Preferences', 'Customize Keyboard…'])
    await page.wait_for_timeout(320)
    modal = await modal_info(page)
    assert modal and modal['title'] == 'Keyboard shortcuts', modal
    await close_modal(page)

    await page.locator('#equation-editor').click()
    await page.keyboard.press('Control+N')
    await page.wait_for_timeout(350)
    state = await page.evaluate('window.Formularly.documentState()')
    assert state['title'] == 'Untitled equation' and state['dirty'] is False, state
    assert await page.evaluate('window.EquationEditor.api.latex') == ''

    check_clean(errors, console_errors)
    await ctx.close()


async def run(base: str, shots: Path):
    from playwright.async_api import async_playwright
    tmpdir = Path(tempfile.mkdtemp(prefix='formularly-menu-check-'))
    async with async_playwright() as p:
        browser = await p.chromium.launch()

        # Main window: menus, commands, dialogs, File System Access save dialog
        ctx, page, errors, console_errors = await open_page(browser, base, [WIN_MOCKS, PICKER_INIT])
        driver = MenuDriver(page)
        assert await page.locator('#equation-editor svg').count() == 1
        await check_menu_structure(page, driver, shots, 'main')
        await check_submenus(page, driver, shots, 'main')
        await check_tools_available(page)
        await check_help_commands(page, driver, shots)
        await check_edit_commands(page, driver, shots)
        await check_view_commands(page, driver, shots)
        await check_format_commands(page, driver, shots)
        await check_style_size_commands(page, driver, shots)
        await check_file_picker(page, driver, shots)
        await check_preferences(page, driver, shots, tmpdir)
        await shot(page, shots, 'main-window')
        check_clean(errors, console_errors)
        await ctx.close()

        await run_bridge_checks(browser, base, shots, tmpdir)
        await run_plain_checks(browser, base, shots, tmpdir)
        await run_focus_checks(browser, base, shots)
        await browser.close()


def main():
    try:
        import playwright  # noqa
    except Exception:
        print('SKIP: playwright not installed')
        return 0
    shots_env = os.environ.get('FORMULARLY_MENU_SHOTS', '')
    shots = Path(shots_env) if shots_env else Path(tempfile.mkdtemp(prefix='formularly-menu-shots-'))
    shots.mkdir(parents=True, exist_ok=True)
    with running_server(ROOT, label='menu_bar_commands_browser') as server:
        print(server_summary(server))
        try:
            asyncio.run(run(server.base, shots))
        except Exception as exc:
            if 'Executable doesn' in str(exc) or 'BrowserType.launch' in str(exc):
                print('SKIP: chromium not installed for Playwright:', exc)
                return 0
            raise
    print('Menu bar command browser checks passed')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
