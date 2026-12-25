"""Browser check for automatic line breaking and range formatting in the editor.

Starts Formularly on a free port, drives it in headless Chromium and verifies
the wrapped SVG layout and LaTeX produced by selection formatting. Skips
cleanly when Playwright or Chromium is unavailable.
"""
from __future__ import annotations

import asyncio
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

HERE = Path(__file__).resolve().parent


ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / ".work" / "screenshots"
LONG = "a+b+c+d+e+f+g+h+i+j+k+l+m+n+o+p+q+r+s+t+u+v+w+x+y+z=0"
METRICS = json.loads((ROOT / "app" / "data" / "font-metrics.json").read_text(encoding="utf-8"))


def ink_edges(ch):
    box = METRICS["ink"][str(ord(ch))]
    return box[0], box[2], box[3], -box[1]


def advance(ch, size):
    return METRICS["widths"][str(ord(ch))] * size


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


async def run(base: str):
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(viewport={"width": 1400, "height": 900})
        await show_palettes(context)
        page = await context.new_page()
        errors, console_errors = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        ole_pending_404 = []
        page.on('response', lambda r: ole_pending_404.append(r.url) if r.status == 404 else None)
        await page.goto(base + "/", wait_until="load")
        await page.wait_for_selector("#equation-editor svg")

        async def apply_latex(src: str):
            await page.locator("#latex-input").fill(src)
            await page.locator("#btn-apply-latex").click()
            await page.wait_for_timeout(350)

        def layout_info():
            return page.evaluate(
                """() => {
                  const svg = document.querySelector('#equation-editor svg');
                  const vb = svg.getAttribute('viewBox').split(/\\s+/).map(Number);
                  const texts = [...svg.querySelectorAll('text')].map(t => ({
                    x: Number(t.getAttribute('x')), y: Number(t.getAttribute('y')), text: t.textContent,
                  }));
                  const rows = new Map();
                  for (const t of texts) {
                    const k = t.y.toFixed(1);
                    if (!rows.has(k)) rows.set(k, []);
                    rows.get(k).push(t);
                  }
                  const starts = [...rows.entries()]
                    .sort((a, b) => Number(a[0]) - Number(b[0]))
                    .map(([, items]) => items.sort((a, b) => a.x - b.x)[0]);
                  return {
                    width: vb[2], height: vb[3], rows: rows.size,
                    starts: starts.map(s => s.text),
                    latex: window.EquationEditor.api.latex,
                  };
                }"""
            )

        await apply_latex(LONG)
        long_info = await layout_info()
        assert long_info["rows"] >= 2, long_info
        assert all(ch in "+=\u2212-,;:" for ch in long_info["starts"][1:]), long_info["starts"]
        SHOTS.mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=str(SHOTS / "editor-wrapped.png"))

        await apply_latex("a+b=c")
        short_info = await layout_info()
        assert short_info["rows"] == 1, short_info
        # The wider editor wraps this equation into two rows (three before), so
        # the check is that the wrapped drawing is clearly taller than one row.
        assert long_info["height"] > short_info["height"] * 1.5, (long_info, short_info)

        # Range selection + accent from the palette wraps the whole selection.
        await page.locator("#equation-editor").focus()
        await page.keyboard.press("Control+a")
        await page.locator('[data-cat="accents"]').click()
        await page.locator('[data-template-id="acc-hat"]').click()
        await page.wait_for_timeout(300)
        assert (await page.evaluate("window.EquationEditor.api.latex")) == "\\hat{a+b=c}", await page.evaluate("window.EquationEditor.api.latex")

        # Undo restores the plain equation and Ctrl+A + Ctrl+B styles every character.
        await page.locator("#equation-editor").focus()
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(200)
        assert (await page.evaluate("window.EquationEditor.api.latex")) == "a+b=c"
        await page.keyboard.press("Control+a")
        await page.locator("#btn-bold").click()
        await page.wait_for_timeout(250)
        assert (await page.evaluate("window.EquationEditor.api.latex")) == "\\mathbf{a+b=c}", await page.evaluate("window.EquationEditor.api.latex")
        await page.locator("#btn-bold").click()
        await page.wait_for_timeout(250)
        assert (await page.evaluate("window.EquationEditor.api.latex")) == "a+b=c"

        # Shift+Arrow selects a partial range; a box wraps only that range.
        await page.locator("#equation-editor").focus()
        await page.keyboard.press("Home")
        for _ in range(3):
            await page.keyboard.press("Shift+ArrowRight")
        await page.locator('[data-cat="boxes"]').click()
        await page.locator('[data-template-id="box-rect"]').click()
        await page.wait_for_timeout(300)
        assert (await page.evaluate("window.EquationEditor.api.latex")) == "\\boxed{a+b}=c", await page.evaluate("window.EquationEditor.api.latex")

        # Live editor SVG geometry: the sum's upper and lower limits clear the
        # sign's ink by the same gap, and the curl product spaces operators
        # and parentheses evenly around the bold vector.
        async def editor_texts():
            return await page.evaluate(
                """() => {
                  const svg = document.querySelector('#equation-editor svg');
                  return {
                    em: Number(svg.getAttribute('data-px-per-em')),
                    texts: [...svg.querySelectorAll('text')].map(t => ({
                      text: t.textContent, x: Number(t.getAttribute('x')),
                      y: Number(t.getAttribute('y')), size: Number(t.getAttribute('font-size')),
                    })),
                  };
                }"""
            )

        await apply_latex("\\sum_{n=1}^{\\infty} \\frac{1}{n^{2}}=\\frac{\\pi^{2}}{6}")
        geom = await editor_texts()
        em, texts = geom["em"], geom["texts"]
        sigma = next(t for t in texts if t["text"] == "∑")
        inf = next(t for t in texts if t["text"] == "∞" and t["y"] < sigma["y"])
        lower_one = next(t for t in texts if t["text"] == "1" and t["y"] > sigma["y"] + 0.4 * em)
        s_left, s_right, s_up, s_down = ink_edges("∑")
        i_left, i_right, i_up, i_down = ink_edges("∞")
        o_left, o_right, o_up, o_down = ink_edges("1")
        sign_top = sigma["y"] - s_up * sigma["size"]
        sign_bottom = sigma["y"] + s_down * sigma["size"]
        gap_above = sign_top - (inf["y"] + i_down * inf["size"])
        gap_below = (lower_one["y"] - o_up * lower_one["size"]) - sign_bottom
        assert 0.24 * em <= gap_above <= 0.26 * em, gap_above / em
        assert 0.24 * em <= gap_below <= 0.26 * em, gap_below / em

        await apply_latex("\\oint_{C} (\\nabla\\times\\mathbf{F})\\cdot d\\mathbf{S}+\\det(A)")
        geom = await editor_texts()
        em, texts = geom["em"], geom["texts"]
        open_p = next(t for t in texts if t["text"] == "(")
        nabla = next(t for t in texts if t["text"] == "∇")
        times = next(t for t in texts if t["text"] == "×")
        bold_f = next(t for t in texts if t["text"] == "\U0001D405")
        close_p = next(t for t in texts if t["text"] == ")" and t["x"] > bold_f["x"])
        gap_before = times["x"] - (nabla["x"] + advance("∇", nabla["size"]))
        gap_after = bold_f["x"] - (times["x"] + advance("×", times["size"]))
        assert abs(gap_before - gap_after) <= 0.01 * em, (gap_before / em, gap_after / em)
        assert abs(gap_before - 4 / 18 * em) <= 0.01 * em, gap_before / em
        p_left, p_right, p_up, p_down = ink_edges("(")
        c_left, c_right, c_up, c_down = ink_edges(")")
        n_left, n_right, n_up, n_down = ink_edges("∇")
        f_left, f_right, f_up, f_down = ink_edges("\U0001D405")
        gap_open = (nabla["x"] + n_left * nabla["size"]) - (open_p["x"] + p_right * open_p["size"])
        gap_close = (close_p["x"] + c_left * close_p["size"]) - (bold_f["x"] + f_right * bold_f["size"])
        assert 0.09 * em <= gap_open <= 0.11 * em, gap_open / em
        assert 0.09 * em <= gap_close <= 0.11 * em, gap_close / em

        assert not errors, f"page errors: {errors}"
        if ole_pending_404 and all(url.endswith("/api/ole/pending") for url in ole_pending_404):
            console_errors = [e for e in console_errors if "Failed to load resource" not in e]
        assert not console_errors, f"console errors: {console_errors}"
        await browser.close()


def main():
    try:
        import playwright  # noqa: F401
    except Exception:
        print("SKIP: playwright not installed")
        return 0
    with running_server(ROOT, label="editor_layout_formatting") as server:
        print(server_summary(server))
        try:
            asyncio.run(run(server.base))
        except Exception as exc:
            if "Executable doesn't exist" in str(exc) or "BrowserType.launch" in str(exc):
                print("SKIP: chromium not installed for Playwright:", exc)
                return 0
            raise
    print("E2E editor layout/formatting checks passed")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
