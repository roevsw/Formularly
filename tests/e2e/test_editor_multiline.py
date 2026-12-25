"""Browser check for several lines in one equation.

Drives the editor in headless Chromium with real key presses and mouse
clicks: Enter opens a new line below, the arrow keys move between lines,
Backspace joins lines, the mouse places the caret in the right line, the
selection and undo work across lines and LaTeX input builds editable lines.
Skips cleanly when Playwright or Chromium is unavailable.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

_E2E_DIR = Path(__file__).resolve().parent
if str(_E2E_DIR) not in sys.path:
    sys.path.insert(0, str(_E2E_DIR))
from server_support import running_server, server_summary  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def shots_dir() -> Path | None:
    value = os.environ.get("FORMULARLY_E2E_SHOTS", "").strip()
    if not value:
        return None
    folder = Path(value)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


async def run(base: str):
    from playwright.async_api import async_playwright

    shots = shots_dir()
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1400, "height": 900})
        errors, console_errors = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        await page.goto(base + "/", wait_until="load")
        await page.wait_for_selector("#equation-editor svg")

        async def doc():
            return await page.evaluate("window.EquationEditor.api.doc")

        async def latex():
            return await page.evaluate("window.EquationEditor.api.latex")

        async def lines():
            data = await doc()
            node = (data.get("children") or [{}])[0]
            if node.get("type") != "lines":
                return None
            return ["".join(c.get("value", "") for c in line) for line in node["lines"]]

        async def focus():
            await page.locator("#equation-editor").focus()

        async def clear():
            await focus()
            await page.keyboard.press("Control+a")
            await page.keyboard.press("Backspace")
            await page.wait_for_timeout(120)

        async def apply_latex(src: str):
            await page.locator("#latex-input").fill(src)
            await page.locator("#btn-apply-latex").click()
            await page.wait_for_timeout(250)
            await focus()

        async def svg_rows():
            return await page.evaluate(
                """() => {
                  const svg = document.querySelector('#equation-editor svg');
                  const texts = [...svg.querySelectorAll('text')].map(t => {
                    const r = t.getBoundingClientRect();
                    return {
                      x: Number(t.getAttribute('x')), y: Number(t.getAttribute('y')), text: t.textContent,
                      left: r.left, right: r.right, top: r.top, bottom: r.bottom, cy: (r.top + r.bottom) / 2,
                    };
                  });
                  const rows = new Map();
                  for (const t of texts) {
                    const key = t.y.toFixed(1);
                    if (!rows.has(key)) rows.set(key, []);
                    rows.get(key).push(t);
                  }
                  return [...rows.entries()]
                    .sort((a, b) => Number(a[0]) - Number(b[0]))
                    .map(([y, items]) => ({ y: Number(y), items: items.sort((a, b) => a.x - b.x) }));
                }"""
            )

        async def caret_box():
            return await page.evaluate(
                """() => {
                  const c = document.querySelector('#equation-editor .eqe-caret');
                  if (!c || c.style.display === 'none') return null;
                  return { y: Number(c.getAttribute('y')), height: Number(c.getAttribute('height')),
                           x: Number(c.getAttribute('x')) };
                }"""
            )

        # Enter starts a new line below with its own box and caret.
        await clear()
        await page.keyboard.type("x=1")
        await page.keyboard.press("Enter")
        await page.wait_for_timeout(150)
        caret_after_enter = await caret_box()
        assert caret_after_enter is not None, "caret is not shown after Enter"
        assert await page.evaluate("document.querySelectorAll('#equation-editor .eqe-placeholder-rect').length") >= 1, "empty line has no box"
        await page.keyboard.type("y=2")
        await page.wait_for_timeout(200)
        assert await lines() == ["x=1", "y=2"], await lines()
        assert await latex() == "\\begin{array}{l} x=1 \\\\ y=2 \\end{array}", await latex()
        rows = await svg_rows()
        assert len(rows) >= 2, rows
        first_row = "".join(t["text"] for t in rows[0]["items"])
        second_row = "".join(t["text"] for t in rows[1]["items"])
        assert "1" in first_row and "=" in first_row, first_row
        assert "2" in second_row and "=" in second_row, second_row
        caret_on_second = await caret_box()
        # Still on the second line: the caret's foot stays below the top of the
        # empty-line caret (an empty line's caret fits its dashed box, which
        # sits lower than the typed text's top).
        assert caret_on_second is not None and caret_on_second["y"] + caret_on_second["height"] > caret_after_enter["y"] + 1, (caret_on_second, caret_after_enter)
        if shots:
            await page.locator("#equation-editor").screenshot(path=str(shots / "multiline-typed.png"))

        # A third empty line shows a box and takes the caret.
        await page.keyboard.press("Enter")
        await page.wait_for_timeout(150)
        assert await lines() == ["x=1", "y=2", ""], await lines()
        placeholders = await page.evaluate("document.querySelectorAll('#equation-editor .eqe-placeholder-rect').length")
        assert placeholders >= 1, "the new empty line draws no box"
        caret_third = await caret_box()
        assert caret_third is not None and caret_third["y"] > caret_on_second["y"], (caret_third, caret_on_second)
        if shots:
            await page.locator("#equation-editor").screenshot(path=str(shots / "multiline-empty-line.png"))
        await page.keyboard.type("z=3")
        await page.wait_for_timeout(150)
        assert await lines() == ["x=1", "y=2", "z=3"], await lines()

        # ArrowUp moves to the line above and typing lands there.
        await page.keyboard.press("ArrowUp")
        await page.keyboard.press("ArrowUp")
        await page.wait_for_timeout(100)
        await page.keyboard.type("A")
        await page.wait_for_timeout(150)
        assert await lines() == ["x=1A", "y=2", "z=3"], await lines()
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(150)
        assert await lines() == ["x=1", "y=2", "z=3"], await lines()

        # ArrowUp and ArrowDown keep the column across a short middle line.
        await apply_latex("\\begin{array}{l} abcd \\\\ e \\\\ fghi \\end{array}")
        await page.keyboard.press("ArrowLeft")
        await page.keyboard.press("ArrowUp")
        await page.keyboard.press("ArrowUp")
        await page.wait_for_timeout(100)
        await page.keyboard.type("X")
        await page.wait_for_timeout(150)
        assert await lines() == ["abcdX", "e", "fghi"], await lines()
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(120)

        # Backspace at the start of a line joins it to the line above.
        await apply_latex("\\begin{array}{l} a=1 \\\\ b=2 \\end{array}")
        await page.keyboard.press("ArrowLeft")
        await page.keyboard.press("Home")
        await page.keyboard.press("Backspace")
        await page.wait_for_timeout(200)
        assert (await doc())["children"][0].get("type") == "char", await doc()
        assert await latex() == "a=1b=2", await latex()
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(200)
        assert await lines() == ["a=1", "b=2"], await lines()

        # A click on the blank margin beside a centred line puts the caret in that line.
        await apply_latex("\\begin{gathered} xxxx=1 \\\\ y=2 \\end{gathered}")
        if shots:
            await page.locator("#equation-editor").screenshot(path=str(shots / "multiline-centered.png"))
        rows = await svg_rows()
        assert len(rows) == 2, rows
        second = rows[1]["items"]
        last_glyph = second[-1]
        await page.mouse.click(last_glyph["right"] + 14, last_glyph["cy"])
        await page.wait_for_timeout(120)
        await page.keyboard.type("Q")
        await page.wait_for_timeout(150)
        assert await lines() == ["xxxx=1", "y=2Q"], await lines()

        # Clicking a glyph line at its start types into the first line.
        rows = await svg_rows()
        first_glyph = rows[0]["items"][0]
        await page.mouse.click(first_glyph["left"] - 8, first_glyph["cy"])
        await page.wait_for_timeout(120)
        await page.keyboard.type("W")
        await page.wait_for_timeout(150)
        assert (await lines())[0].startswith("W"), await lines()
        assert (await lines())[1] == "y=2Q", await lines()

        # Selection across lines deletes both lines' contents, undo restores them.
        await apply_latex("\\begin{array}{l} a=1 \\\\ b=2 \\end{array}")
        await page.keyboard.press("ArrowLeft")
        await page.keyboard.press("ArrowUp")
        await page.keyboard.press("Home")
        await page.keyboard.press("Shift+ArrowDown")
        await page.keyboard.press("Shift+End")
        await page.wait_for_timeout(120)
        selection_rects = await page.evaluate("document.querySelectorAll('#equation-editor .eqe-selection-rect').length")
        assert selection_rects >= 1, "no selection highlight across lines"
        await page.keyboard.press("Backspace")
        await page.wait_for_timeout(200)
        assert await lines() == ["", ""], await lines()
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(200)
        assert await lines() == ["a=1", "b=2"], await lines()

        # Select All + Delete removes the whole multi-line equation; undo restores it.
        await focus()
        await page.keyboard.press("Control+a")
        await page.keyboard.press("Delete")
        await page.wait_for_timeout(150)
        assert (await doc())["children"] == [], await doc()
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(150)
        assert await lines() == ["a=1", "b=2"], await lines()

        # Format alignment shortcuts: Ctrl+Shift+L/J/R change the horizontal alignment.
        await apply_latex("\\begin{aligned} x &= 1 \\\\ y &= 2 \\end{aligned}")
        await page.keyboard.press("Control+Shift+R")
        await page.wait_for_timeout(150)
        assert (await doc())["children"][0].get("align") == "right", await doc()
        assert await lines() == ["x=1", "y=2"], await lines()
        await page.keyboard.press("Control+Shift+L")
        await page.wait_for_timeout(150)
        assert (await doc())["children"][0].get("align") == "left", await doc()
        await page.keyboard.press("Control+Shift+J")
        await page.wait_for_timeout(150)
        assert (await doc())["children"][0].get("align") == "center", await doc()
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(150)
        assert (await doc())["children"][0].get("align") == "left", await doc()
        await apply_latex("\\begin{aligned} x + y &= 1 \\\\ x - y &= 2 \\end{aligned}")

        # LaTeX input with aligned builds lines aligned at =.
        assert await lines() == ["x+y=1", "x-y=2"], await lines()
        node = (await doc())["children"][0]
        assert node.get("align") == "at=", node
        assert await latex() == "\\begin{aligned} x+y & =1 \\\\ x-y & =2 \\end{aligned}", await latex()
        if shots:
            await page.locator("#equation-editor").screenshot(path=str(shots / "multiline-align-at-equals.png"))
        # Editing a line updates both the document and the LaTeX text.
        await page.keyboard.press("ArrowLeft")
        await page.keyboard.type("+3")
        await page.wait_for_timeout(200)
        assert await lines() == ["x+y=1", "x-y=2+3"], await lines()
        assert "&" in await latex(), await latex()
        assert await page.locator("#latex-input").input_value() == await latex()

        assert not errors, f"page errors: {errors}"
        assert not console_errors, f"console errors: {console_errors}"
        await browser.close()


def main():
    try:
        import playwright  # noqa: F401
    except Exception:
        print("SKIP: playwright not installed")
        return 0
    with running_server(ROOT, label="editor_multiline") as server:
        print(server_summary(server))
        try:
            asyncio.run(run(server.base))
        except Exception as exc:
            if "Executable doesn't exist" in str(exc) or "BrowserType.launch" in str(exc):
                print("SKIP: chromium not installed for Playwright:", exc)
                return 0
            raise
    print("E2E editor multi-line checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
