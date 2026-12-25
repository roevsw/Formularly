"""Browser E2E checks for workspace tab reachability and search-box spacing.

Loads the application at 1342 px and narrower widths and verifies that every
workspace mode can still be opened: tabs that fit are clicked directly, the
rest are selected from the More menu. Also measures the Symbols, Library and
History search boxes so the magnifier icon never overlaps the text, in both
light and dark themes. Playwright and Chromium are optional; the script exits
with status 0 and a SKIP line when they are unavailable.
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
from server_support import running_server, show_palettes, server_summary  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

WIDTHS = (1920, 1600, 1342, 1280, 1024, 900, 768, 480, 360, 320)
PANELS = (
    "equation",
    "calculator",
    "chemistry",
    "solve",
    "graph",
    "handwriting",
    "library",
    "periodic",
    "history",
)
LABELS = {
    "equation": "Editor",
    "calculator": "Calculator",
    "chemistry": "Chemistry",
    "solve": "Solve & Steps",
    "graph": "Graph",
    "handwriting": "Handwriting",
    "library": "Library",
    "periodic": "Periodic table",
    "history": "History",
}

LAYOUT_JS = r"""() => {
  const nav = document.querySelector('.mode-tabs');
  const wrap = document.querySelector('.mode-tabs-wrap');
  const more = document.querySelector('#mode-tabs-more');
  const menu = document.querySelector('#mode-tabs-menu');
  const actions = document.querySelector('.topbar-actions');
  const brand = document.querySelector('.brand');
  const nr = nav.getBoundingClientRect();
  const mr = more.getBoundingClientRect();
  const ar = actions.getBoundingClientRect();
  const br = brand.getBoundingClientRect();
  const tabs = [...document.querySelectorAll('.mode-tab')].map((tab) => {
    const r = tab.getBoundingClientRect();
    return {
      panel: tab.dataset.panel,
      label: tab.textContent.trim(),
      left: r.left,
      right: r.right,
      width: r.width,
      visible: r.left >= nr.left - 0.5 && r.right <= nr.right + 0.5 && r.width > 0,
    };
  });
  return {
    nav: { left: nr.left, right: nr.right, width: nr.width, scrollWidth: nav.scrollWidth, clientWidth: nav.clientWidth },
    more: {
      hidden: more.hidden,
      display: getComputedStyle(more).display,
      left: mr.left, right: mr.right, top: mr.top, bottom: mr.bottom,
      width: mr.width, height: mr.height,
      expanded: more.getAttribute('aria-expanded'),
    },
    menu: { hidden: menu.hidden, count: menu.querySelectorAll('.mode-tabs-menu-item').length },
    actions: { left: ar.left, right: ar.right, top: ar.top, bottom: ar.bottom },
    brand: { left: br.left, right: br.right, top: br.top, bottom: br.bottom, text: brand.textContent.replace(/\s+/g, ' ').trim() },
    wrapClass: wrap.className,
    overflow: nav.scrollWidth - nav.clientWidth > 1,
    tabs,
    viewport: { width: window.innerWidth, height: window.innerHeight },
  };
}"""

SEARCH_JS = r"""(inputId) => {
  const input = document.getElementById(inputId);
  const box = input.closest('.search-box');
  const icon = box.querySelector('svg');
  const ir = input.getBoundingClientRect();
  const sr = icon.getBoundingClientRect();
  const cs = getComputedStyle(input);
  const border = parseFloat(cs.borderLeftWidth) || 0;
  const padding = parseFloat(cs.paddingLeft) || 0;
  return {
    visible: ir.width > 1 && ir.height > 1,
    paddingLeft: cs.paddingLeft,
    inputLeft: ir.left,
    inputRight: ir.right,
    iconLeft: sr.left,
    iconRight: sr.right,
    textStart: ir.left + border + padding,
    gap: ir.left + border + padding - sr.right,
    iconInside: sr.left >= ir.left - 0.5 && sr.right <= ir.right + 0.5,
  };
}"""


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


async def select_panel(page, panel: str, layout: dict) -> bool:
    """Open a workspace mode; returns True when the More menu was used."""
    tab = next(item for item in layout["tabs"] if item["panel"] == panel)
    if tab["visible"]:
        await page.locator(f'.mode-tab[data-panel="{panel}"]').click()
        used_menu = False
    else:
        await page.locator("#mode-tabs-more").click()
        await page.wait_for_timeout(40)
        menu = page.locator("#mode-tabs-menu")
        assert await menu.is_visible(), f"More menu did not open for {panel}"
        items = page.locator(".mode-tabs-menu-item")
        assert await items.count() == len(PANELS), await items.count()
        item = page.locator(f'.mode-tabs-menu-item[data-mode-panel="{panel}"]')
        assert await item.is_visible(), f"menu item missing for {panel}"
        await item.click()
        used_menu = True
    await page.wait_for_timeout(50)
    active = await page.evaluate(
        """() => ({
          tab: document.querySelector('.mode-tab.active')?.dataset.panel || null,
          selected: document.querySelector('.mode-tab.active')?.getAttribute('aria-selected'),
          panel: document.querySelector('.panel-content.active')?.dataset.panelContent || null,
          panelBox: (() => {
            const el = document.querySelector('.panel-content.active');
            if (!el) return null;
            const r = el.getBoundingClientRect();
            return { width: r.width, height: r.height };
          })(),
          menuHidden: document.querySelector('#mode-tabs-menu').hidden,
          expanded: document.querySelector('#mode-tabs-more').getAttribute('aria-expanded'),
          navScrollLeft: document.querySelector('.mode-tabs').scrollLeft,
          tabBox: (() => {
            const tab = document.querySelector('.mode-tab.active');
            const nav = document.querySelector('.mode-tabs');
            if (!tab || !nav) return null;
            const tr = tab.getBoundingClientRect();
            const nr = nav.getBoundingClientRect();
            return { left: tr.left, right: tr.right, navLeft: nr.left, navRight: nr.right };
          })(),
        })"""
    )
    assert active["tab"] == panel, (panel, active)
    assert active["selected"] == "true", (panel, active)
    assert active["panel"] == panel, (panel, active)
    assert active["panelBox"] and active["panelBox"]["width"] > 0 and active["panelBox"]["height"] > 0, (panel, active)
    assert active["menuHidden"] is True and active["expanded"] == "false", (panel, active)
    if used_menu:
        box = active["tabBox"]
        assert box["left"] >= box["navLeft"] - 1 and box["right"] <= box["navRight"] + 1, (
            panel,
            "active tab was not revealed inside the strip",
            box,
        )
    return used_menu


async def run(base: str) -> None:
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        for width in WIDTHS:
            context = await browser.new_context(viewport={"width": width, "height": 900})
            await show_palettes(context)
            page = await context.new_page()
            page_errors: list[str] = []
            console_errors: list[str] = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            await page.goto(base + "/", wait_until="load")
            await page.wait_for_timeout(700)

            layout = await page.evaluate(LAYOUT_JS)
            assert "e" in layout["brand"]["text"] and "iπ" in layout["brand"]["text"], layout["brand"]
            assert [tab["panel"] for tab in layout["tabs"]] == list(PANELS), layout["tabs"]
            for tab in layout["tabs"]:
                assert tab["label"] == LABELS[tab["panel"]], (tab["panel"], tab["label"])

            # The strip is either fully visible or backed by a visible More button
            # that never overlaps the brand or the top-bar actions.
            assert layout["more"]["hidden"] == (not layout["overflow"]), (width, layout["more"], layout["nav"])
            if layout["overflow"]:
                assert layout["more"]["display"] != "none" and layout["more"]["width"] > 0, (width, layout["more"])
                assert layout["more"]["right"] <= layout["viewport"]["width"] + 0.5, (width, layout["more"])
                assert layout["more"]["left"] >= layout["actions"]["left"] - 0.5 or layout["more"]["right"] <= layout["actions"]["left"] + 0.5, (
                    width,
                    "More button overlaps top-bar actions",
                    layout["more"],
                    layout["actions"],
                )
                assert layout["more"]["left"] >= layout["brand"]["right"] - 0.5, (width, layout["more"], layout["brand"])
            else:
                assert all(tab["visible"] for tab in layout["tabs"]), (width, layout["tabs"])

            # Every mode is reachable at every width; hidden tabs come from the menu
            # and the newly active tab scrolls into the strip.
            used_menu = 0
            for panel in PANELS:
                if await select_panel(page, panel, layout):
                    used_menu += 1
            if layout["overflow"]:
                assert used_menu >= 1, (width, "overflowing strip never used the More menu")

            # Menu keyboard support: Enter opens, Escape closes and restores focus.
            if layout["overflow"]:
                await page.locator("#mode-tabs-more").focus()
                await page.keyboard.press("Enter")
                await page.wait_for_timeout(60)
                menu = page.locator("#mode-tabs-menu")
                assert await menu.is_visible()
                assert await page.locator(".mode-tabs-menu-item").count() == len(PANELS)
                labels = await page.locator(".mode-tabs-menu-item").evaluate_all(
                    "els => els.map(el => el.textContent.replace(/\\s+/g, ' ').trim())"
                )
                for item_label, panel in zip(labels, PANELS):
                    assert item_label.startswith(LABELS[panel]), (width, panel, item_label)
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(60)
                assert await menu.is_hidden()
                assert await page.evaluate("document.activeElement.id") == "mode-tabs-more"

            # Clicking outside the strip closes the open menu.
            if layout["overflow"] and width == 1342:
                await page.locator("#mode-tabs-more").click()
                await page.wait_for_timeout(60)
                assert await page.locator("#mode-tabs-menu").is_visible()
                await page.locator(".editor-column").click(position={"x": 40, "y": 40})
                await page.wait_for_timeout(60)
                assert await page.locator("#mode-tabs-menu").is_hidden()

            # Tablist arrow/Home/End keys keep working and reveal the focused tab.
            await page.locator("#tab-equation").focus()
            await page.keyboard.press("End")
            await page.wait_for_timeout(80)
            assert await page.evaluate("document.querySelector('.mode-tab.active')?.dataset.panel") == "history"
            tab_box = await page.evaluate(
                """() => {
                  const tab = document.querySelector('.mode-tab.active').getBoundingClientRect();
                  const nav = document.querySelector('.mode-tabs').getBoundingClientRect();
                  return { left: tab.left, right: tab.right, navLeft: nav.left, navRight: nav.right };
                }"""
            )
            assert tab_box["left"] >= tab_box["navLeft"] - 1 and tab_box["right"] <= tab_box["navRight"] + 1, (
                width,
                "End key did not reveal the History tab",
                tab_box,
            )

            # Search boxes: the magnifier icon must not cover the text in Symbols,
            # Library or History, in light and dark themes.
            for theme in ("light", "dark"):
                if theme == "dark":
                    toggle = page.locator("#btn-theme")
                    if await page.evaluate("document.documentElement.dataset.theme") != "dark":
                        await toggle.click()
                    await page.wait_for_timeout(200)
                    assert await page.evaluate("document.documentElement.dataset.theme") == "dark"
                for panel, input_id in (
                    ("equation", "symbol-search"),
                    ("library", "library-search"),
                    ("history", "history-search"),
                ):
                    current = await page.evaluate(LAYOUT_JS)
                    await select_panel(page, panel, current)
                    metrics = await page.evaluate(SEARCH_JS, input_id)
                    assert metrics["visible"], (width, theme, input_id, metrics)
                    assert metrics["paddingLeft"] == "29px", (width, theme, input_id, metrics)
                    assert metrics["iconInside"], (width, theme, input_id, metrics)
                    assert metrics["gap"] >= 4, (width, theme, input_id, "icon overlaps text", metrics)
            if await page.evaluate("document.documentElement.dataset.theme") == "dark":
                await page.locator("#btn-theme").click()
                await page.wait_for_timeout(150)

            assert not page_errors, (width, f"page errors: {page_errors}")
            assert not console_errors, (width, f"console errors: {console_errors}")
            await context.close()

        # Resizing the same page updates the overflow control without a reload.
        context = await browser.new_context(viewport={"width": 1600, "height": 900})
        await show_palettes(context)
        page = await context.new_page()
        page_errors = []
        console_errors = []
        page.on("pageerror", lambda exc: page_errors.append(str(exc)))
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        await page.goto(base + "/", wait_until="load")
        await page.wait_for_timeout(700)
        for width in (1600, 1920, 1342, 1024, 900, 480, 360, 320, 1342):
            await page.set_viewport_size({"width": width, "height": 900})
            await page.wait_for_timeout(180)
            resized = await page.evaluate(LAYOUT_JS)
            assert resized["more"]["hidden"] == (not resized["overflow"]), (width, resized["more"], resized["nav"])
            assert resized["more"]["right"] <= resized["viewport"]["width"] + 0.5, (width, resized["more"])
            if resized["more"]["hidden"]:
                assert all(tab["visible"] for tab in resized["tabs"]), (width, resized["tabs"])
            if resized["overflow"]:
                await page.locator("#mode-tabs-more").click()
                await page.wait_for_timeout(50)
                assert await page.locator("#mode-tabs-menu").is_visible(), width
                await page.locator('.mode-tabs-menu-item[data-mode-panel="history"]').click()
                await page.wait_for_timeout(50)
                assert await page.evaluate("document.querySelector('.mode-tab.active')?.dataset.panel") == "history", width
                assert await page.evaluate("document.querySelector('#mode-tabs-menu').hidden") is True, width
        assert not page_errors, f"page errors after resizing: {page_errors}"
        assert not console_errors, f"console errors after resizing: {console_errors}"
        await context.close()
        await browser.close()


def main() -> int:
    try:
        import playwright  # noqa: F401
    except Exception:
        print("SKIP: playwright not installed")
        return 0
    with running_server(ROOT, label="workspace_tabs_search") as server:
        print(server_summary(server))
        try:
            asyncio.run(run(server.base))
        except Exception as exc:
            if "Executable doesn" in str(exc) or "BrowserType.launch" in str(exc):
                print("SKIP: chromium not installed for Playwright:", exc)
                return 0
            raise
    print("Workspace tab reachability and search box checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
