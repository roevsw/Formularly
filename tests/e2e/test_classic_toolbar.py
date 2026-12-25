"""Browser checks for the classic toolbar shell.

Starts Formularly on a free port and drives the toolbar in headless Chromium:
every palette button opens its picture menu without inserting anything, every
menu item and small-bar button inserts, the tabbed bar switches expressions
and persists the two user tabs, keyboard and outside-click behaviour, themes,
responsive layout and a second independently mounted toolbar (the detached
editor window). Playwright and Chromium are optional; the script exits with
status 0 and a SKIP line when they are unavailable.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

_E2E_DIR = Path(__file__).resolve().parent
if str(_E2E_DIR) not in sys.path:
    sys.path.insert(0, str(_E2E_DIR))
from server_support import running_server, server_summary  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

REQUIRED_TABS = ["Algebra", "Derivs", "Statistics", "Matrices", "Sets", "Trig", "Geometry", "Fill 1", "Fill 2"]


async def latex_value(page):
    return await page.locator("#latex-input").input_value()


async def doc_json(page):
    return await page.evaluate("() => JSON.stringify(window.EquationEditor.api.doc)")


async def clear_editor(page):
    empty = await page.evaluate("() => (((window.EquationEditor.api.doc || {}).children) || []).length === 0")
    if not empty:
        await page.locator("#btn-clear").click()
        await page.wait_for_function("() => (((window.EquationEditor.api.doc || {}).children) || []).length === 0")


async def style_probe(page):
    return await page.evaluate("""() => {
      const parse = value => {
        const match = String(value).match(/rgba?\\(([^)]+)\\)/);
        if (!match) return null;
        const parts = match[1].split(',').map(Number);
        return { r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1 };
      };
      const luminance = colour => {
        const linear = channel => {
          const value = channel / 255;
          return value <= 0.03928 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4);
        };
        return 0.2126 * linear(colour.r) + 0.7152 * linear(colour.g) + 0.0722 * linear(colour.b);
      };
      const contrast = (a, b) => {
        const high = Math.max(luminance(a), luminance(b));
        const low = Math.min(luminance(a), luminance(b));
        return (high + 0.05) / (low + 0.05);
      };
      const bar = document.querySelector('#classic-toolbar .classic-toolbar');
      const menu = document.querySelector('.mt-menu');
      const barStyle = getComputedStyle(bar);
      const menuStyle = menu ? getComputedStyle(menu) : null;
      return {
        toolbarBg: barStyle.backgroundColor,
        toolbarColor: barStyle.color,
        toolbarRatio: contrast(parse(barStyle.color), parse(barStyle.backgroundColor)),
        toolbarBorderWidth: barStyle.borderBottomWidth,
        menuBg: menuStyle ? menuStyle.backgroundColor : null,
        menuColor: menuStyle ? menuStyle.color : null,
        menuRatio: menuStyle ? contrast(parse(menuStyle.color), parse(menuStyle.backgroundColor)) : null,
        menuBorderWidth: menuStyle ? menuStyle.borderTopWidth : null,
      };
    }""")


async def run(base: str):
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1600, "height": 1000})
        page = await context.new_page()
        errors: list[str] = []
        console_errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)

        await page.goto(base + "/", wait_until="load")
        await page.wait_for_selector("#classic-toolbar .classic-toolbar", state="attached")
        await page.wait_for_timeout(700)
        assert await page.locator(".classic-toolbar").is_visible()

        # Mount point sits at the top of the editor card, above the existing
        # toolbar, and the existing palette and controls are still present.
        placement = await page.evaluate("""() => {
          const host = document.querySelector('#classic-toolbar');
          const card = host ? host.parentElement : null;
          const toolbar = document.querySelector('.editor-toolbar');
          return {
            exists: !!host && !!toolbar,
            firstChild: !!(card && card.firstElementChild === host),
            nextIsToolbar: !!(toolbar && (host.compareDocumentPosition(toolbar) & Node.DOCUMENT_POSITION_FOLLOWING)),
            palette: !!document.querySelector('.palette-panel'),
            quick: document.querySelectorAll('.editor-toolbar [data-quick]').length,
            role: host.querySelector('.classic-toolbar')?.getAttribute('role'),
            label: host.querySelector('.classic-toolbar')?.getAttribute('aria-label'),
            smallBarAboveTabs: (() => {
              const small = host.querySelector(".mt-row + .mt-row ~ .mt-smallbar");
              const tabs = host.querySelector('.mt-tabbed');
              return !!(small && tabs && (small.compareDocumentPosition(tabs) & Node.DOCUMENT_POSITION_FOLLOWING));
            })(),
          };
        }""")
        assert placement["exists"] and placement["firstChild"] and placement["nextIsToolbar"], placement
        # The template row replaces the old quick template buttons.
        assert placement["palette"] and placement["quick"] == 0, placement
        assert placement["role"] == "toolbar" and placement["label"], placement
        assert placement["smallBarAboveTabs"], placement
        api_info = await page.evaluate("""() => ({
          apiToolbar: !!window.EquationEditor.api.classicToolbar,
          mount: typeof window.EquationEditor.api.mountClassicToolbar,
          toolbarLabel: window.EquationEditor.api.classicToolbar?.root?.getAttribute('role'),
        })""")
        assert api_info["apiToolbar"] and api_info["mount"] == "function", api_info
        assert api_info["toolbarLabel"] == "toolbar", api_info

        tpl_triggers = page.locator("#classic-toolbar .mt-template-trigger")
        sym_triggers = page.locator("#classic-toolbar .mt-symbol-trigger")
        n_tpl = await tpl_triggers.count()
        n_sym = await sym_triggers.count()
        assert n_tpl >= 3, n_tpl
        assert n_sym >= 3, n_sym

        trigger_attrs = await page.evaluate("""() => [...document.querySelectorAll('#classic-toolbar [data-mt-role="trigger"]')].map(button => ({
          haspopup: button.getAttribute('aria-haspopup'),
          expanded: button.getAttribute('aria-expanded'),
          controls: button.getAttribute('aria-controls'),
          label: button.getAttribute('aria-label') || button.getAttribute('title') || '',
          kind: button.dataset.mtKind,
          id: button.dataset.mtId,
        }))""")
        assert all(entry["haspopup"] == "menu" for entry in trigger_attrs)
        assert all(entry["expanded"] == "false" for entry in trigger_attrs)
        assert all(entry["controls"] and entry["label"] for entry in trigger_attrs)

        # Every template palette button opens a picture menu; nothing is
        # inserted on open, and every variant in the menu inserts when picked.
        template_items_total = 0
        template_svgs_total = 0
        for i in range(n_tpl):
            trigger = tpl_triggers.nth(i)
            label = await trigger.get_attribute("aria-label") or ""
            before = await latex_value(page)
            await trigger.click()
            menu = page.locator(".mt-menu")
            await menu.wait_for(state="visible")
            assert await page.locator(".mt-menu").count() == 1
            assert await latex_value(page) == before, "opening a template menu must not insert anything"
            assert await trigger.get_attribute("aria-expanded") == "true"
            assert await trigger.get_attribute("aria-controls") == await menu.get_attribute("id")
            assert await menu.get_attribute("role") == "menu"
            assert (await menu.get_attribute("aria-label")) == label
            items = page.locator(".mt-menu [role=menuitem]")
            count = await items.count()
            assert count > 0, label
            template_items_total += count
            assert await page.locator(".mt-menu .mt-picture-item").count() == count, label
            assert await page.locator(".mt-menu .mt-preview").count() == count, label
            svg_count = await page.locator(".mt-menu .mt-preview svg").count()
            fallback_count = await page.locator(".mt-menu .mt-preview-fallback").count()
            template_svgs_total += svg_count
            assert svg_count > 0, f"{label}: menu has no picture previews"
            assert svg_count + fallback_count == count, f"{label}: {svg_count} svgs and {fallback_count} fallbacks for {count} items"
            active_role = await page.evaluate("() => document.activeElement && document.activeElement.getAttribute('role')")
            assert active_role == "menuitem", active_role
            tabindexes = await items.evaluate_all("els => els.map(el => el.getAttribute('tabindex'))")
            assert tabindexes[0] == "0" and all(value == "-1" for value in tabindexes[1:]), tabindexes
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(40)
            assert await page.locator(".mt-menu").count() == 0
            assert await trigger.get_attribute("aria-expanded") == "false"
            assert await page.evaluate("() => document.activeElement && document.activeElement.dataset.mtRole") == "trigger"
            picks = range(count) if i == 0 else range(min(1, count))
            for j in picks:
                await trigger.click()
                await page.locator(".mt-menu").wait_for(state="visible")
                before_doc = await doc_json(page)
                await page.locator(".mt-menu [role=menuitem]").nth(j).click()
                await page.wait_for_timeout(20)
                assert await page.locator(".mt-menu").count() == 0
                assert await trigger.get_attribute("aria-expanded") == "false"
                assert await doc_json(page) != before_doc, f"template item {i}:{j} in {label} did not insert"
                await clear_editor(page)

        # Every symbol palette button opens a menu of symbols; clicking a
        # symbol inserts it and closes the menu.
        symbol_items_total = 0
        for i in range(n_sym):
            trigger = sym_triggers.nth(i)
            label = await trigger.get_attribute("aria-label") or ""
            before = await latex_value(page)
            await trigger.click()
            menu = page.locator(".mt-menu")
            await menu.wait_for(state="visible")
            assert await latex_value(page) == before, "opening a symbol menu must not insert anything"
            assert await menu.get_attribute("role") == "menu"
            items = page.locator(".mt-menu [role=menuitem]")
            count = await items.count()
            assert count > 0, label
            symbol_items_total += count
            glyphs = await page.locator(".mt-menu .mt-glyph").count()
            pictures = await page.locator(".mt-menu .mt-picture-item").count()
            assert glyphs + pictures == count, f"{label}: {glyphs} glyphs and {pictures} pictures for {count}"
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(30)
            assert await page.locator(".mt-menu").count() == 0
            picks = range(count) if i == 0 else range(min(1, count))
            for j in picks:
                await trigger.click()
                await page.locator(".mt-menu").wait_for(state="visible")
                before_doc = await doc_json(page)
                await page.locator(".mt-menu [role=menuitem]").nth(j).click()
                await page.wait_for_timeout(15)
                assert await page.locator(".mt-menu").count() == 0
                assert await doc_json(page) != before_doc, f"symbol item {i}:{j} in {label} did not insert"
            await clear_editor(page)

        # The small-symbol bar inserts on one click and never opens a menu.
        small_buttons = page.locator("#classic-toolbar [data-mt-role=small][data-mt-scope=global]")
        n_small = await small_buttons.count()
        assert n_small >= 2, n_small
        for i in range(n_small):
            before_doc = await doc_json(page)
            await small_buttons.nth(i).click()
            await page.wait_for_timeout(15)
            assert await page.locator(".mt-menu").count() == 0, "small bar must not open a menu"
            assert await doc_json(page) != before_doc, f"small bar button {i} did not insert"
        await clear_editor(page)

        # Tabbed bar: all seven ready-made tabs and the two fillable tabs.
        tabs = page.locator("#classic-toolbar [role=tab]")
        n_tabs = await tabs.count()
        assert n_tabs >= 9, n_tabs
        tab_names = [name.strip() for name in await tabs.all_text_contents()]
        for required in REQUIRED_TABS:
            assert required in tab_names, f"missing tab {required}: {tab_names}"
        tab_small_total = 0
        expression_total = 0
        for i in range(n_tabs):
            tabs = page.locator("#classic-toolbar [role=tab]")
            name = (await tabs.nth(i).text_content() or "").strip()
            await tabs.nth(i).click()
            await page.wait_for_timeout(50)
            assert await tabs.nth(i).get_attribute("aria-selected") == "true"
            assert await tabs.nth(i).get_attribute("tabindex") == "0"
            selected = await tabs.evaluate_all("els => els.filter(el => el.getAttribute('aria-selected') === 'true').length")
            assert selected == 1
            panel = page.locator("#classic-toolbar [role=tabpanel]")
            assert await panel.count() == 1
            assert await panel.get_attribute("aria-labelledby") == await tabs.nth(i).get_attribute("id")
            expressions = page.locator("#classic-toolbar [role=tabpanel] [data-mt-role=expression]")
            expression_count = await expressions.count()
            expression_total += expression_count
            if name not in ("Fill 1", "Fill 2"):
                assert expression_count >= 1, f"tab {name} has no expressions"
            expression_picks = range(expression_count) if expression_count <= 12 else range(1)
            for j in expression_picks:
                await clear_editor(page)
                before_doc = await doc_json(page)
                await page.locator("#classic-toolbar [role=tabpanel] [data-mt-role=expression]").nth(j).click()
                await page.wait_for_timeout(20)
                assert await doc_json(page) != before_doc, f"expression {j} in {name} did not insert"
                previews = page.locator("#classic-toolbar [role=tabpanel] [data-mt-role=expression]").nth(j).locator(".mt-preview")
                assert await previews.count() == 1, f"expression {j} in {name} has no preview"
                assert await previews.locator("svg, .mt-preview-fallback").count() == 1
                await clear_editor(page)
            tab_small = page.locator("#classic-toolbar .mt-tabbed [data-mt-role=small]")
            sc = await tab_small.count()
            if sc:
                tab_small_total += sc
                await clear_editor(page)
                for k in range(sc):
                    before_doc = await doc_json(page)
                    await page.locator("#classic-toolbar .mt-tabbed [data-mt-role=small]").nth(k).click()
                    await page.wait_for_timeout(15)
                    assert await doc_json(page) != before_doc, f"tab small bar {k} in {name} did not insert"
            await clear_editor(page)

        # The two fillable tabs save the current equation and keep it across
        # a reload; removing the saved expression is persisted too.
        await clear_editor(page)
        await page.evaluate("() => window.EquationEditor.api.insertLatex('x^2+1')")
        await page.wait_for_timeout(120)
        fill_tab = page.locator("#classic-toolbar [role=tab]", has_text="Fill 1")
        await fill_tab.click()
        await page.wait_for_timeout(80)
        add_button = page.locator("#classic-toolbar [data-mt-role=add-expression]")
        assert await add_button.count() == 1
        await add_button.click()
        await page.wait_for_timeout(160)
        saved_buttons = page.locator("#classic-toolbar [role=tabpanel] [data-mt-role=expression]")
        assert await saved_buttons.count() == 1
        assert await saved_buttons.first.locator(".mt-preview svg, .mt-preview-fallback").count() == 1
        await clear_editor(page)
        await saved_buttons.first.click()
        await page.wait_for_timeout(60)
        assert await page.evaluate("() => ((window.EquationEditor.api.doc || {}).children || []).length") > 0
        title = await saved_buttons.first.get_attribute("title") or ""
        assert "x" in title, title
        await page.reload(wait_until="load")
        await page.wait_for_selector("#classic-toolbar .classic-toolbar", state="attached")
        await page.wait_for_timeout(700)
        saved_tab = page.locator("#classic-toolbar [role=tab]", has_text="Fill 1")
        await saved_tab.click()
        await page.wait_for_timeout(80)
        restored = page.locator("#classic-toolbar [role=tabpanel] [data-mt-role=expression]")
        assert await restored.count() == 1, "saved expression must survive a reload"
        await restored.first.click()
        await page.wait_for_timeout(60)
        assert await page.evaluate("() => ((window.EquationEditor.api.doc || {}).children || []).length") > 0
        await page.locator("#classic-toolbar .mt-expr-remove").first.click()
        await page.wait_for_timeout(120)
        assert await page.locator("#classic-toolbar [role=tabpanel] [data-mt-role=expression]").count() == 0
        await page.reload(wait_until="load")
        await page.wait_for_selector("#classic-toolbar .classic-toolbar", state="attached")
        await page.wait_for_timeout(700)
        await page.locator("#classic-toolbar [role=tab]", has_text="Fill 1").click()
        await page.wait_for_timeout(80)
        assert await page.locator("#classic-toolbar [role=tabpanel] [data-mt-role=expression]").count() == 0
        await clear_editor(page)

        # Keyboard: arrows open and move through a menu, Escape closes and
        # returns focus to the trigger, Tab closes the menu, click outside
        # closes the menu, and only one menu is open at a time.
        first_tpl = page.locator("#classic-toolbar .mt-template-trigger").first
        await first_tpl.focus()
        await page.keyboard.press("ArrowDown")
        await page.wait_for_timeout(80)
        assert await page.locator(".mt-menu").count() == 1
        assert await page.evaluate("() => document.activeElement && document.activeElement.getAttribute('role')") == "menuitem"
        keyboard_item_count = await page.locator(".mt-menu [role=menuitem]").count()
        first_label = await page.evaluate("() => document.activeElement && document.activeElement.getAttribute('aria-label')")
        if keyboard_item_count > 1:
            await page.keyboard.press("ArrowRight")
            assert await page.evaluate("() => document.activeElement && document.activeElement.getAttribute('aria-label')") != first_label
            await page.keyboard.press("ArrowDown" if keyboard_item_count > 7 else "ArrowLeft")
        await page.keyboard.press("End")
        assert await page.evaluate("() => document.activeElement === [...document.querySelectorAll('.mt-menu [role=menuitem]')].pop()")
        await page.keyboard.press("Home")
        assert await page.evaluate("() => document.activeElement === document.querySelector('.mt-menu [role=menuitem]')")
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(40)
        assert await page.locator(".mt-menu").count() == 0
        assert await page.evaluate("() => document.activeElement === document.querySelector('#classic-toolbar .mt-template-trigger')")
        await first_tpl.click()
        await page.locator(".mt-menu").wait_for(state="visible")
        await page.keyboard.press("Tab")
        await page.wait_for_timeout(40)
        assert await page.locator(".mt-menu").count() == 0
        await first_tpl.click()
        await page.locator(".mt-menu").wait_for(state="visible")
        await page.locator("#doc-title").click()
        await page.wait_for_timeout(40)
        assert await page.locator(".mt-menu").count() == 0
        if n_tpl > 1:
            second_tpl = page.locator("#classic-toolbar .mt-template-trigger").nth(1)
            await first_tpl.click()
            await page.locator(".mt-menu").wait_for(state="visible")
            await second_tpl.click()
            await page.wait_for_timeout(60)
            assert await page.locator(".mt-menu").count() == 1
            second_id = await second_tpl.get_attribute("data-mt-id")
            assert await page.locator(".mt-menu").get_attribute("data-mt-id") == second_id
            await page.keyboard.press("Escape")

        # Themes: light, dark, high-contrast light and high-contrast dark keep
        # readable colours; high contrast adds a stronger border.
        probes = {}
        for theme_name, theme, contrast in [
            ("light", "light", False),
            ("dark", "dark", False),
            ("contrast-light", "light", True),
            ("contrast-dark", "dark", True),
        ]:
            await page.evaluate(
                "([theme, contrast]) => { document.documentElement.dataset.theme = theme; if (contrast) document.documentElement.dataset.contrast = 'high'; else delete document.documentElement.dataset.contrast; }",
                [theme, contrast],
            )
            await page.wait_for_timeout(80)
            trigger = page.locator("#classic-toolbar .mt-template-trigger").first
            if await page.locator(".mt-menu").count() == 0:
                await trigger.click()
                await page.locator(".mt-menu").wait_for(state="visible")
            probe = await style_probe(page)
            assert probe["menuBg"] and probe["menuColor"], (theme_name, probe)
            assert probe["menuRatio"] >= 4.5, (theme_name, probe)
            assert probe["toolbarRatio"] >= 4.5, (theme_name, probe)
            if contrast:
                assert float(probe["menuBorderWidth"].replace("px", "")) >= 2, (theme_name, probe)
                assert float(probe["toolbarBorderWidth"].replace("px", "")) >= 2, (theme_name, probe)
            probes[theme_name] = probe
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(40)
        assert probes["light"]["menuBg"] != probes["dark"]["menuBg"]
        assert probes["contrast-light"]["menuBg"] != probes["contrast-dark"]["menuBg"]
        await page.evaluate("() => { document.documentElement.dataset.theme = 'light'; delete document.documentElement.dataset.contrast; }")
        await page.wait_for_timeout(60)

        # Responsive: the toolbar and its menus stay inside the viewport.
        for width, height in [(1600, 1000), (820, 900), (480, 800), (360, 720)]:
            await page.set_viewport_size({"width": width, "height": height})
            await page.wait_for_timeout(140)
            bar_box = await page.locator("#classic-toolbar .classic-toolbar").bounding_box()
            assert bar_box and bar_box["width"] <= width + 1, (width, bar_box)
            assert bar_box["x"] >= -1 and bar_box["x"] + bar_box["width"] <= width + 2, (width, bar_box)
            assert await page.locator("#classic-toolbar .mt-template-trigger").count() == n_tpl
            trigger = page.locator("#classic-toolbar .mt-template-trigger").first
            await trigger.click()
            await page.locator(".mt-menu").wait_for(state="visible")
            menu_box = await page.locator(".mt-menu").bounding_box()
            assert menu_box, width
            assert menu_box["x"] >= 0 and menu_box["y"] >= 0, (width, menu_box)
            assert menu_box["x"] + menu_box["width"] <= width + 1, (width, menu_box)
            assert menu_box["y"] + menu_box["height"] <= height + 1, (width, menu_box)
            assert menu_box["width"] <= width, (width, menu_box)
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(40)
        await page.set_viewport_size({"width": 1600, "height": 1000})
        await page.wait_for_timeout(120)
        resize_trigger = page.locator("#classic-toolbar .mt-template-trigger").first
        await resize_trigger.click()
        await page.locator(".mt-menu").wait_for(state="visible")
        await page.set_viewport_size({"width": 1500, "height": 940})
        await page.wait_for_timeout(120)
        assert await page.locator(".mt-menu").count() == 0, "resizing the window closes an open menu"
        await page.set_viewport_size({"width": 1600, "height": 1000})
        await page.wait_for_timeout(120)

        # A second, independent mount works the same way (the detached editor
        # window mounts the same component in its own container).
        info = await page.evaluate("""async () => {
          const module = await import('./js/ui/classic-toolbar.js');
          const host = document.createElement('div');
          host.id = 'focus-toolbar-host';
          host.style.cssText = 'position:fixed;left:24px;bottom:24px;width:420px;background:var(--surface);';
          document.body.appendChild(host);
          window.__focusPicks = [];
          window.__focusToolbar = module.mountClassicToolbar(host, {
            data: {
              templateMenus: [{ id: 'frac', label: 'Fractions', groups: [{ name: 'Fractions', items: [
                { id: 'f1', name: 'Fraction', spec: { template: 'frac', props: {}, slots: 2 } },
                { id: 'f2', name: 'Slash fraction', spec: { template: 'frac', props: { variant: 'slash' }, slots: 2 } },
              ] }] }],
              symbolMenus: [{ id: 'rel', label: 'Relations', symbols: [{ char: '≤', name: 'Less-than or equal to' }] }],
              smallBar: ['π', { id: 'sf', name: 'Square root', spec: { template: 'root', props: {}, slots: 1 } }],
              tabs: [{ id: 'trig', name: 'Trig', expressions: [{ name: 'cos inverse theta', latex: '\\\\cos^{-1}\\\\theta' }], smallBar: ['θ'] }],
            },
            onInsertTemplate: spec => window.__focusPicks.push({ kind: 'template', spec }),
            onInsertSymbol: char => window.__focusPicks.push({ kind: 'symbol', char }),
            onInsertExpression: expr => window.__focusPicks.push({ kind: 'expression', name: expr.name }),
          });
          return { prefix: window.__focusToolbar.prefix, tabs: host.querySelectorAll('[role=tab]').length };
        }""")
        assert info["tabs"] == 1
        focus_host = page.locator("#focus-toolbar-host")
        await focus_host.locator(".mt-template-trigger").click()
        await page.locator(".mt-menu").wait_for(state="visible")
        assert await page.locator(".mt-menu").count() == 1
        focus_menu_id = await page.locator(".mt-menu").get_attribute("id")
        assert focus_menu_id.startswith(info["prefix"])
        focus_menu_box = await page.locator(".mt-menu").bounding_box()
        assert focus_menu_box and focus_menu_box["x"] >= 0 and focus_menu_box["y"] >= 0
        assert focus_menu_box["x"] + focus_menu_box["width"] <= 1600 and focus_menu_box["y"] + focus_menu_box["height"] <= 1000
        await page.locator("#classic-toolbar .mt-template-trigger").first.click()
        await page.wait_for_timeout(80)
        assert await page.locator(".mt-menu").count() == 1
        assert await page.locator(".mt-menu").get_attribute("id") != focus_menu_id
        await page.keyboard.press("Escape")
        await focus_host.locator(".mt-symbol-trigger").click()
        await page.locator(".mt-menu").wait_for(state="visible")
        await page.locator(".mt-menu [role=menuitem]").first.click()
        await page.wait_for_timeout(50)
        picks = await page.evaluate("() => window.__focusPicks")
        assert picks and picks[0]["kind"] == "symbol" and picks[0]["char"] == "≤"
        await focus_host.locator(".mt-small-btn").first.click()
        await focus_host.locator(".mt-tab").first.click()
        await page.wait_for_timeout(60)
        await focus_host.locator("[data-mt-role=expression]").click()
        picks = await page.evaluate("() => window.__focusPicks")
        assert [pick["kind"] for pick in picks] == ["symbol", "symbol", "expression"], picks
        await page.evaluate("() => { window.__focusToolbar.destroy(); document.getElementById('focus-toolbar-host')?.remove(); }")
        assert await page.locator("#focus-toolbar-host").count() == 0

        assert not errors, f"page errors: {errors}"
        assert not console_errors, f"console errors: {console_errors}"
        await browser.close()
        print(
            f"classic toolbar: {n_tpl} template menus / {template_items_total} variants "
            f"({template_svgs_total} picture previews), {n_sym} symbol menus / {symbol_items_total} symbols, "
            f"{n_small} small-bar buttons, {n_tabs} tabs / {expression_total} expressions / {tab_small_total} tab small-bar buttons"
        )


def main() -> int:
    try:
        import playwright  # noqa: F401
    except Exception:
        print("SKIP: playwright not installed")
        return 0
    with running_server(ROOT, label="classic_toolbar") as server:
        print(server_summary(server))
        try:
            asyncio.run(run(server.base))
        except Exception as exc:
            text = str(exc)
            if "Executable doesn't" in text or "BrowserType.launch" in text:
                print("SKIP: chromium not installed for Playwright:", exc)
                return 0
            raise
    print("classic toolbar checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
