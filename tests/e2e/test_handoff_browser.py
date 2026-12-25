"""Browser checks for the local handoff channel on the native server.

Starts `formularly serve` on a free port, opens the app in headless Chromium and
drives the full flow: an add-in style request is delivered over the event
stream, the equation loads in the open window, an edit is saved, a window-mode
request opens its own tab and claims the document, and an exported document is
updated in place through the equation update endpoint. Playwright and Chromium
are optional; the script prints SKIP and exits 0 when they are unavailable.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_E2E_DIR = Path(__file__).resolve().parent
if str(_E2E_DIR) not in sys.path:
    sys.path.insert(0, str(_E2E_DIR))
from server_support import running_server, server_summary  # noqa: E402
sys.path.insert(0, str(ROOT))


def request_json(url: str, method: str = "GET", payload=None, headers=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    # A test is a local client, not a page: it says so, as the own-page check requires.
    merged = {"Accept": "application/json", "X-Formularly-Client": "local"}
    if data is not None:
        merged["Content-Type"] = "application/json"
    if headers:
        merged.update(headers)
    request = urllib.request.Request(url, data=data, headers=merged, method=method)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            body = response.read()
            try:
                parsed = json.loads(body.decode("utf-8")) if body else None
            except Exception:
                parsed = None
            return response.status, {k.lower(): v for k, v in response.headers.items()}, parsed, body
    except urllib.error.HTTPError as error:
        body = error.read()
        try:
            parsed = json.loads(body.decode("utf-8"))
        except Exception:
            parsed = None
        return error.code, {k.lower(): v for k, v in error.headers.items()}, parsed, body


async def run(base: str, workdir: Path) -> None:
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch()
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
        page = await context.new_page()
        errors: list[str] = []
        console_errors: list[str] = []
        handoff_console_errors: list[str] = []
        handoff_failed: list[str] = []

        def watch(target):
            target.on("pageerror", lambda exc: errors.append(str(exc)))

            def on_console(message):
                if message.type != "error":
                    return
                text = message.text
                console_errors.append(text)
                location = message.location or {}
                url = str(location.get("url", ""))
                if "/api/handoff" in url or "/api/handoff" in text:
                    handoff_console_errors.append(f"{text} ({url})")

            target.on("console", on_console)
            target.on("requestfailed", lambda request: (
                handoff_failed.append(f"{request.method} {request.url}: {request.failure}")
                if "/api/handoff" in request.url else None
            ))

        watch(page)
        await page.goto(base + "/", wait_until="load")
        await page.wait_for_selector("#equation-editor svg", timeout=15000)
        await page.wait_for_function(
            "() => document.querySelector('#sb-handoff')?.dataset.state === 'connected'",
            timeout=10000,
        )

        snapshot = await page.evaluate("""async () => {
          const r = await fetch('/api/handoff/activity', {headers: {Accept: 'application/json'}});
          return {status: r.status, body: await r.json()};
        }""")
        assert snapshot["status"] == 200, snapshot
        assert snapshot["body"]["ok"] is True, snapshot
        assert snapshot["body"]["subscribers"] >= 1, snapshot

        async def open_request(path: Path, mode: str, title: str, request_id: str):
            return await page.evaluate("""async ({path, mode, title, requestId}) => {
              const sessionResponse = await fetch('/api/handoff/session', {headers: {Accept: 'application/json'}});
              const session = await sessionResponse.json();
              if (!sessionResponse.ok || !session.ok || !session.token) {
                return {stage: 'session', status: sessionResponse.status, body: session};
              }
              const response = await fetch('/api/handoff/open', {
                method: 'POST',
                headers: {'Content-Type': 'application/json', Authorization: `Bearer ${session.token}`},
                body: JSON.stringify({
                  request_id: requestId,
                  path,
                  mode,
                  issued_at: Math.floor(Date.now() / 1000),
                  origin: 'word',
                  title,
                }),
              });
              let body = null;
              try { body = await response.json(); } catch { body = null; }
              return {stage: 'open', status: response.status, body};
            }""", {"path": str(path), "mode": mode, "title": title, "requestId": request_id})

        document = workdir / "handoff-from-word.tex"
        document.write_text("x^2 + 1", encoding="utf-8")
        request_id = "1" * 32
        opened = await open_request(document, "panel", "Handoff from Word", request_id)
        assert opened["stage"] == "open" and opened["status"] == 200, opened
        assert opened["body"]["ok"] is True, opened
        assert opened["body"]["action"] == "delivered", opened
        assert opened["body"]["delivered"] == 1, opened
        assert opened["body"]["client_id"], opened

        await page.wait_for_function(
            "() => document.querySelector('#doc-title')?.value === 'Handoff from Word'",
            timeout=10000,
        )
        await page.wait_for_function(
            "() => { const v = (document.querySelector('#latex-input')?.value || '').replace(/\\s+/g, ''); return v === 'x^{2}+1' || v === 'x^2+1'; }",
            timeout=10000,
        )
        pending = await page.evaluate("""async () => {
          const r = await fetch('/api/handoff/activity', {headers: {Accept: 'application/json'}});
          return await r.json();
        }""")
        assert pending["pending"] == 0, pending

        # Edit the loaded equation and save it as an .eqe file.
        await page.locator("#latex-input").fill("y = 2x + 3")
        await page.wait_for_timeout(500)
        rendered = await page.locator("#equation-editor svg").get_attribute("data-latex")
        assert rendered and "2x" in rendered, rendered
        saved = workdir / "saved.eqe"
        # The desktop file picker is not available in headless Chromium; use
        # the documented download fallback so this check stays deterministic.
        await page.evaluate("() => { window.showSaveFilePicker = undefined; return true; }")
        async with page.expect_download() as download_info:
            await page.locator("#btn-save").click()
        download = await download_info.value
        await download.save_as(str(saved))
        assert download.suggested_filename.endswith(".eqe"), download.suggested_filename
        payload = json.loads(saved.read_text(encoding="utf-8"))
        assert payload["title"] == "Handoff from Word", payload.get("title")
        assert "2x" in payload["latex"], payload.get("latex")

        # A window-mode request returns a URL that claims the document itself.
        second_document = workdir / "window-handoff.tex"
        second_document.write_text("\\frac{1}{2}", encoding="utf-8")
        windowed = await open_request(second_document, "window", "Window handoff", "2" * 32)
        assert windowed["stage"] == "open" and windowed["status"] == 200, windowed
        assert windowed["body"]["action"] == "open_url", windowed
        window_url = windowed["body"]["window_url"]
        assert "?handoff=" in window_url, window_url
        window_page = await context.new_page()
        watch(window_page)
        await window_page.goto(window_url, wait_until="load")
        await window_page.wait_for_function(
            "() => document.querySelector('#doc-title')?.value === 'Window handoff'",
            timeout=10000,
        )
        await window_page.wait_for_function(
            "() => (document.querySelector('#latex-input')?.value || '').includes('\\\\frac{1}{2}')",
            timeout=10000,
        )
        await window_page.wait_for_function(
            "() => !location.search.includes('handoff=')",
            timeout=10000,
        )
        assert "handoff=" not in window_page.url, window_page.url
        assert "handoff=" not in await window_page.evaluate("location.href")
        await window_page.close()

        # Update an exported document in place through the equation update API.
        status, export_headers, _, docx_bytes = request_json(
            base + "/api/export/docx",
            method="POST",
            payload={"title": "Handoff Update", "latex": "x^2+1"},
        )
        assert status == 200, status
        equation_id = export_headers.get("x-equation-id", "")
        assert equation_id, export_headers
        docx_path = workdir / "handoff-update.docx"
        docx_path.write_bytes(docx_bytes)
        status, _, update, _ = request_json(
            base + "/api/equation/update",
            method="POST",
            payload={"id": equation_id, "latex": "y = 2x + 3", "file": str(docx_path)},
        )
        assert status == 200, update
        assert update["ok"] is True, update
        assert update["id"] == equation_id, update
        assert update["rev"] == 2, update
        assert update["previous_latex"] == "x^{2}+1", update
        assert update["file"] == str(docx_path), update
        assert docx_path.stat().st_size > 1000

        assert not errors, f"page errors: {errors}"
        assert not handoff_console_errors, f"handoff console errors: {handoff_console_errors}"
        assert not handoff_failed, f"handoff request failures: {handoff_failed}"
        if console_errors:
            print(f"console errors observed: {console_errors}")
        await browser.close()


def main() -> int:
    try:
        import playwright  # noqa: F401
    except Exception:
        print("SKIP: playwright not installed")
        return 0
    with tempfile.TemporaryDirectory(prefix="formularly-handoff-e2e-") as temp:
        workdir = Path(temp)
        with running_server(ROOT, mode="native", label="handoff_browser") as server:
            print(server_summary(server))
            try:
                asyncio.run(run(server.base, workdir))
            except Exception as exc:
                text = str(exc)
                if "Executable doesn" in text or "BrowserType.launch" in text:
                    print("SKIP: chromium not installed for Playwright:", exc)
                    return 0
                raise
            print("Handoff browser checks passed")
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
