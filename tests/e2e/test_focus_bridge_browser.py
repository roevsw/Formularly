"""Focus-window bridge checks in headless Chromium.

Loads the editor, checks that the focus bridge is available and builds the
expected ``?focus=<tool>&win=<id>`` addresses, that a standalone service
reports that no desktop shell is managing it, and that ``openFocus`` falls
back to a pop-up window in the browser. Playwright and Chromium are optional;
the script exits with status 0 and a SKIP line when unavailable.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
REPO_ROOT = HERE.parents[2]
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
from server_support import running_server, server_summary  # noqa: E402

ENV_KEYS = ("FORMULARLY_CONFIG_DIR", "FORMULARLY_RUNTIME_DIR", "FORMULARLY_DATA_DIR")


def run() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        print("Playwright is not installed — skipping focus bridge browser check.")
        return 0

    checks = 0

    def check(condition: bool, label: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            raise AssertionError(label)

    sandbox = Path(tempfile.mkdtemp(prefix="formularly-focus-bridge-"))
    saved = {key: os.environ.get(key) for key in ENV_KEYS}
    os.environ["FORMULARLY_CONFIG_DIR"] = str(sandbox / "config")
    os.environ["FORMULARLY_RUNTIME_DIR"] = str(sandbox / "runtime")
    os.environ["FORMULARLY_DATA_DIR"] = str(sandbox / "data")
    os.environ.pop("FORMULARLY_DESKTOP_CHANNEL", None)
    try:
        with running_server(REPO_ROOT, label="focus_bridge") as server:
            print(server_summary(server))
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
                context = browser.new_context(
                    service_workers="block", viewport={"width": 1200, "height": 800}
                )
                page = context.new_page()
                errors: list[str] = []
                page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
                page.on(
                    "console",
                    lambda msg: errors.append(f"console: {msg.text}")
                    if msg.type == "error" and "Failed to load resource" not in msg.text
                    else None,
                )
                page.goto(server.base + "/", wait_until="load", timeout=60000)
                page.wait_for_function(
                    "() => typeof window.formularlyDesktop?.openFocus === 'function'",
                    timeout=8000,
                )
                check(True, "focus bridge is available on the editor page")

                bridge = page.evaluate(
                    """() => ({
                      tools: [...window.formularlyDesktop.focusTools],
                      url: window.formularlyDesktop.focusUrl('calculator'),
                      windowed: window.formularlyDesktop.focusUrl('periodic', 'w-1'),
                    })"""
                )
                check(len(bridge["tools"]) == 9, f"nine tools are exposed: {bridge['tools']}")
                check("calculator" in bridge["tools"], "calculator is one of the tools")
                check(bridge["url"] == server.base + "/?focus=calculator", bridge["url"])
                check(
                    bridge["windowed"] == server.base + "/?focus=periodic&win=w-1",
                    bridge["windowed"],
                )

                status = page.evaluate(
                    """async () => {
                      const res = await fetch('/api/desktop/focus', {
                        method: 'POST',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({tool: 'calculator'}),
                      });
                      const data = await res.json();
                      return {status: res.status, code: data.code, ok: data.ok};
                    }"""
                )
                check(
                    status["status"] == 503
                    and status["code"] == "desktop_unavailable"
                    and status["ok"] is False,
                    f"standalone service reports desktop_unavailable: {status}",
                )

                # Without a desktop shell openFocus opens a pop-up window for
                # the tool's focus address.
                with context.expect_page(timeout=15000) as popup_info:
                    page.evaluate(
                        """() => { window.__focusResult = window.formularlyDesktop.openFocus('calculator'); }"""
                    )
                popup = popup_info.value
                popup.wait_for_load_state("load", timeout=30000)
                check("?focus=calculator" in popup.url, f"popup address is the focus address: {popup.url}")
                page.wait_for_function("() => window.__focusResult !== undefined", timeout=5000)
                result = page.evaluate("() => window.__focusResult")
                check(
                    isinstance(result, dict) and result.get("ok") is True,
                    f"bridge reports the pop-up: {result}",
                )
                check(result.get("opened") == "popup", f"opened as a pop-up: {result}")

                # A named focus window keeps its identifier in the pop-up address.
                with context.expect_page(timeout=15000) as named_info:
                    page.evaluate(
                        """() => { window.__namedResult = window.formularlyDesktop.openFocus({tool: 'periodic', window: 'w-1'}); }"""
                    )
                named = named_info.value
                named.wait_for_load_state("load", timeout=30000)
                check(
                    "?focus=periodic&win=w-1" in named.url,
                    f"named popup keeps the window id: {named.url}",
                )
                page.wait_for_function("() => window.__namedResult !== undefined", timeout=5000)
                named_result = page.evaluate("() => window.__namedResult")
                check(named_result.get("ok") is True, f"named pop-up opened: {named_result}")

                check(not errors, f"no page errors on the editor page: {errors}")
                browser.close()
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(sandbox, ignore_errors=True)

    print(f"PASS focus bridge browser checks: {checks} passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
