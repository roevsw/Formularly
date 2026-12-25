"""Browser check for the template row catalogue, preview pictures and insertion.

Loads the template menu module in headless Chromium, renders every menu
picture, checks the LaTeX of representative variants and inserts integral
variants through the live editor.  Skips cleanly when Playwright or Chromium
is unavailable.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

_E2E_DIR = Path(__file__).resolve().parent
if str(_E2E_DIR) not in sys.path:
    sys.path.insert(0, str(_E2E_DIR))
from server_support import running_server, server_summary  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


async def run(base: str):
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1400, "height": 900})
        errors, console_errors, failed = [], [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("response", lambda r: failed.append(r.url) if r.status >= 400 else None)
        await page.goto(base + "/", wait_until="load")
        await page.wait_for_selector("#equation-editor svg")
        await page.wait_for_timeout(600)

        summary = await page.evaluate(
            """async () => {
              const mod = await import('./js/ui/classic-toolbar-templates.js');
              window.__mt = mod;
              const menus = mod.CLASSIC_TEMPLATE_MENUS.map(menu => ({
                id: menu.id, label: menu.label, icon: menu.icon,
                items: menu.items.map(item => ({
                  id: item.id, name: item.name, template: item.template,
                  svg: mod.templatePreviewSvg(item),
                  latex: mod.templatePreviewLatex(item),
                  slots: mod.templateSlotCount(item),
                })),
              }));
              window.__mtMenus = menus;
              const host = document.createElement('div');
              host.id = 'mt-preview-check';
              host.style.cssText = 'position:fixed;left:-10000px;top:0;width:1400px;display:flex;flex-wrap:wrap;gap:6px';
              let cells = 0;
              for (const menu of menus) {
                for (const item of menu.items) {
                  const cell = document.createElement('div');
                  cell.className = 'mt-preview-cell';
                  cell.dataset.itemId = item.id;
                  cell.innerHTML = item.svg;
                  host.appendChild(cell);
                  cells += 1;
                }
              }
              document.body.appendChild(host);
              const svgs = [...host.querySelectorAll('.mt-preview-cell svg')];
              return {
                menus: menus.length,
                items: menus.reduce((n, menu) => n + menu.items.length, 0),
                cells,
                rendered: svgs.filter(svg => {
                  const box = svg.getBoundingClientRect();
                  return box.width > 2 && box.height > 2;
                }).length,
                badSvg: menus.flatMap(menu => menu.items.filter(item => !item.svg.startsWith('<svg') || !item.latex)),
                emptyMenus: menus.filter(menu => !menu.items.length || !menu.label || !menu.icon).map(menu => menu.id),
                menuIds: menus.map(menu => menu.id),
              };
            }"""
        )
        assert summary["menus"] >= 10, summary["menus"]
        assert summary["items"] > 200, summary["items"]
        assert summary["badSvg"] == [], summary["badSvg"][:3]
        assert summary["emptyMenus"] == [], summary["emptyMenus"]
        assert summary["rendered"] == summary["cells"] == summary["items"], summary
        for menu_id in ["integrals", "sums", "products", "scripts", "fences", "fractions", "overunder", "arrows", "matrices"]:
            assert menu_id in summary["menuIds"], menu_id

        latex_by_id = await page.evaluate(
            """() => Object.fromEntries(window.__mtMenus.flatMap(menu => menu.items.map(item => [item.id, item.latex])))"""
        )
        assert "\\int_{a}" in latex_by_id["int-lower"], latex_by_id["int-lower"]
        assert "\\int\\limits_{a}^{b}" in latex_by_id["int-def-abovebelow"], latex_by_id["int-def-abovebelow"]
        assert "\\iint_{a}^{b}" in latex_by_id["iint-beside"], latex_by_id["iint-beside"]
        assert "\\iint\\limits_{a}^{b}" in latex_by_id["iint-abovebelow"], latex_by_id["iint-abovebelow"]
        assert "\\sum\\nolimits_{k=1}^{n}" in latex_by_id["sum-inline"], latex_by_id["sum-inline"]
        assert "\\mathop{∱}_{a}^{b}" in latex_by_id["cwint-beside"], latex_by_id["cwint-beside"]
        assert "\\tensor{x}{i}{j}{k}{l}" in latex_by_id["tensor"], latex_by_id["tensor"]
        # Matrices come without brackets; the fence is chosen separately.
        assert "\\begin{matrix} a & b & c" in latex_by_id["mat-custom"], latex_by_id["mat-custom"]
        assert "\\int^{b}" in latex_by_id["int-upper"], latex_by_id["int-upper"]
        assert "a" in latex_by_id["fence-int-closed-open"] and "\\right)" in latex_by_id["fence-int-closed-open"], latex_by_id["fence-int-closed-open"]

        inserted = await page.evaluate(
            """async () => {
              const out = {};
              const api = window.EquationEditor.api;
              for (const id of ['int', 'int-lower', 'int-def', 'int-def-abovebelow', 'iint-none', 'sum-none']) {
                document.querySelector('#btn-clear').click();
                api.insertTemplate(window.__mt.templateSpec(id));
                const doc = api.doc;
                out[id] = {
                  latex: api.latex,
                  template: doc.children[0]?.template,
                  props: doc.children[0]?.props,
                  cursor: null,
                };
              }
              document.querySelector('#btn-clear').click();
              return out;
            }"""
        )
        assert "hasSub" not in inserted["int"]["props"] and "hasSup" not in inserted["int"]["props"]
        assert inserted["int-lower"]["props"].get("hasSub") is True and "hasSup" not in inserted["int-lower"]["props"]
        assert inserted["int-def"]["props"].get("hasSub") is True and inserted["int-def"]["props"].get("hasSup") is True
        assert inserted["int-def-abovebelow"]["props"].get("limits") == "abovebelow"
        assert "hasSub" not in inserted["iint-none"]["props"] and "hasSup" not in inserted["iint-none"]["props"]
        assert "hasSub" not in inserted["sum-none"]["props"] and "hasSup" not in inserted["sum-none"]["props"]

        # Type into a picked integral variant in the live editor: body, lower
        # limit then upper limit, and check the LaTeX that comes out.
        await page.evaluate(
            """() => {
              const api = window.EquationEditor.api;
              document.querySelector('#btn-clear').click();
              api.insertTemplate(window.__mt.templateSpec('int-def-abovebelow'));
              document.querySelector('#equation-editor').focus();
            }"""
        )
        await page.keyboard.type("x")
        await page.keyboard.press("Tab")
        await page.keyboard.type("0")
        await page.keyboard.press("Tab")
        await page.keyboard.type("1")
        await page.wait_for_timeout(250)
        typed = await page.evaluate("() => window.EquationEditor.api.latex")
        compact = "".join(typed.split())
        assert compact == "\\int\\limits_{0}^{1}x", typed

        assert errors == [], errors
        unexpected = [m for m in console_errors if "Failed to load resource" not in m]
        assert unexpected == [], unexpected[:3]
        assert all("/api/ole/pending" in url for url in failed), failed[:3]
        await browser.close()


def main():
    try:
        import playwright  # noqa: F401
    except Exception:
        print("SKIP: playwright not installed")
        return 0
    with running_server(ROOT, label="classic_toolbar_templates") as server:
        print(server_summary(server))
        try:
            asyncio.run(run(server.base))
        except Exception as exc:
            if "Executable doesn't exist" in str(exc) or "BrowserType.launch" in str(exc):
                print("SKIP: chromium not installed for Playwright:", exc)
                return 0
            raise
    print("E2E template row checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
