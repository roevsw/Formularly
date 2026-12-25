"""Startup responsiveness checks for the web application shell.

Loads the editor in headless Chromium and checks the properties that keep the
startup path light: hidden workspace panels are not built before they are
opened, the template palette owns one click listener after plugin templates
are registered, the editor has no spurious internal scrollbar and ignores a
scrollbar-width change while still re-rendering for a real width change, and
the main thread is idle shortly after startup.  Playwright and Chromium are
optional; the script exits with status 0 and a SKIP line when unavailable.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve()
REPO_ROOT = HERE.parents[2]
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
from server_support import running_server, show_palettes, server_summary  # noqa: E402


WIDE_EQUATION = " + ".join(f"\\frac{{x_{{{i}}}^2+{i}}}{{{i + 1}}}" for i in range(20))


def run() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        print("Playwright is not installed — skipping startup browser check.")
        return 0

    checks = 0

    def check(condition: bool, label: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            raise AssertionError(label)

    with running_server(REPO_ROOT, label="app_startup") as server:
        print(server_summary(server))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(service_workers="block", viewport={"width": 1560, "height": 1000})
            show_palettes(context)
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
            page.on(
                "console",
                lambda msg: errors.append(f"console: {msg.text}")
                if msg.type == "error" and "Failed to load resource" not in msg.text
                else None,
            )
            page.add_init_script(
                """
                window.__longTasks = [];
                try {
                  new PerformanceObserver(list => {
                    for (const entry of list.getEntries()) window.__longTasks.push(entry.duration);
                  }).observe({ entryTypes: ['longtask'] });
                } catch (error) { /* long task timing is optional */ }
                """
            )
            cdp = context.new_cdp_session(page)
            cdp.send("Performance.enable")
            page.goto(server.base + "/", wait_until="load", timeout=60000)
            page.wait_for_function(
                "() => window.EquationEditor && window.EquationEditor.plugins.some(p => p.manifest?.id === 'physics-pack')",
                timeout=8000,
            )
            page.wait_for_selector(".template-btn", timeout=8000)
            page.wait_for_timeout(1200)

            dom = page.evaluate(
                """() => ({
                  nodes: document.querySelectorAll('*').length,
                  buttons: document.querySelectorAll('button').length,
                  pickerNodes: document.querySelectorAll('#element-picker-mount *').length,
                  pluginTabs: [...document.querySelectorAll('#template-tabs .cat-tab')].map(el => el.textContent.trim()),
                })"""
            )
            # The classic toolbar, menu bar and view bars add measured elements
            # at startup (0.3.0.6: 1,948 nodes / 476 buttons; 0.4.1.0: 2,759 /
            # 595) while menus, tab contents and the element picker stay lazy.
            check(dom["nodes"] <= 3000, f"startup DOM stays small (got {dom['nodes']} elements)")
            check(dom["buttons"] <= 650, f"startup builds fewer buttons (got {dom['buttons']})")
            check(dom["pickerNodes"] == 0, "the periodic-table panel is built only when opened")
            check(any("Physics" in label for label in dom["pluginTabs"]), "plugin templates are registered")

            metrics0 = {item["name"]: item["value"] for item in cdp.send("Performance.getMetrics")["metrics"]}
            page.wait_for_timeout(1000)
            metrics1 = {item["name"]: item["value"] for item in cdp.send("Performance.getMetrics")["metrics"]}
            idle_tasks = metrics1["TaskDuration"] - metrics0["TaskDuration"]
            check(idle_tasks < 0.5, f"main thread is idle after startup (task time {idle_tasks:.3f}s)")
            long_tasks = page.evaluate("window.__longTasks")
            check(not long_tasks or max(long_tasks) < 3000, f"no blocking startup task (long tasks {long_tasks})")

            # One click listener on the palette tab strip, even after the bundled
            # plugin registered its three templates (each used to re-bind it).
            remote = cdp.send("Runtime.evaluate", {"expression": "document.querySelector('#template-tabs')"})
            listeners = cdp.send("DOMDebugger.getEventListeners", {"objectId": remote["result"]["objectId"]})["listeners"]
            clicks = [item for item in listeners if item.get("type") == "click"]
            check(len(clicks) == 1, f"template tab strip has one click listener (got {len(clicks)})")

            # A tall, wide draft must not overflow the editor box (which would
            # add a vertical scrollbar on Windows and feed back into layout).
            parsed = page.evaluate(
                "async (tex) => { const m = await import('./js/core/latex.js'); return m.parseLatex(tex).doc; }",
                WIDE_EQUATION,
            )
            page.evaluate(
                "(ast) => localStorage.setItem('eqe.draft', JSON.stringify({ title: 'wide', ast, time: Date.now() }))",
                parsed,
            )
            page.reload(wait_until="load", timeout=60000)
            page.wait_for_selector("#equation-editor svg", timeout=8000)
            page.wait_for_timeout(500)
            box = page.evaluate(
                "() => { const el = document.querySelector('#equation-editor'); return { client: el.clientHeight, scroll: el.scrollHeight, width: el.clientWidth }; }"
            )
            check(box["scroll"] <= box["client"], f"editor content fits its box ({box})")

            # Reserving a scrollbar gutter changes the content box only; the
            # border box is unchanged, so the editor must not re-render.
            page.evaluate("document.querySelector('#equation-editor svg').__keep = 1")
            page.add_style_tag(content=".equation-editor { scrollbar-gutter: stable; scrollbar-width: thin; }")
            page.wait_for_timeout(350)
            kept = page.evaluate("document.querySelector('#equation-editor svg')?.__keep === 1")
            check(kept, "a scrollbar gutter change does not trigger an editor re-render")

            # A real border-box width change still renders the equation again.
            page.evaluate("document.querySelector('#equation-editor').style.width = '500px'")
            page.wait_for_timeout(400)
            rerendered = page.evaluate("document.querySelector('#equation-editor svg')?.__keep !== 1")
            check(rerendered, "a real editor width change re-renders the equation")

            # The periodic table is created on first use.
            page.click('[data-panel="periodic"]')
            page.wait_for_selector("#element-picker-mount .ep-el", timeout=8000)
            picker_nodes = page.evaluate("document.querySelectorAll('#element-picker-mount *').length")
            check(picker_nodes > 500, f"periodic-table panel mounts on demand (got {picker_nodes} nodes)")

            check(not errors, "no browser errors: " + "; ".join(errors[:5]))
            browser.close()

    print(f"Application startup browser checks passed: {checks}")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
