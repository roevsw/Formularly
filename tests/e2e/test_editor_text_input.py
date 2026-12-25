"""Browser check for text input arriving without key presses.

Drives the editor in headless Chromium with Playwright's text insertion,
Chrome DevTools Protocol Input.insertText/Input.imeSetComposition, synthetic
input events and ordinary key presses, and verifies that the equation AST,
caret placement, composition preview and undo behave the same for all of them.
Skips cleanly when Playwright or Chromium is unavailable.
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


async def run(base: str):
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(viewport={"width": 1400, "height": 900})
        page = await ctx.new_page()
        errors, console_errors = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        await page.goto(base + "/", wait_until="load")
        await page.wait_for_selector("#equation-editor svg")
        cdp = await ctx.new_cdp_session(page)
        mount = page.locator("#equation-editor")

        async def latex():
            return await page.evaluate("window.EquationEditor.api.latex")

        async def dom_state():
            return await page.evaluate(
                """() => {
                  const m = document.getElementById('equation-editor');
                  const svg = m.querySelector('svg');
                  const stray = [...m.childNodes].filter(node => {
                    if (node.nodeType === 3) return !!node.textContent;
                    if (node.nodeType !== 1) return false;
                    if (node === svg) return false;
                    if (node.classList.contains('eqe-empty-hint')) return false;
                    if (node.classList.contains('eqe-input-anchor')) {
                      return (node.textContent || '').replace(/\\u200b/g, '') !== '';
                    }
                    return true;
                  }).length;
                  const anchor = m.querySelector('.eqe-input-anchor');
                  return {
                    active: document.activeElement?.id || document.activeElement?.tagName,
                    stray,
                    composing: m.classList.contains('eqe-composing'),
                    anchor: (anchor?.textContent || '').replace(/\\u200b/g, ''),
                  };
                }"""
            )

        async def clear_editor():
            await page.locator("#btn-clear").click()
            await page.wait_for_timeout(80)
            await mount.focus()
            await page.wait_for_timeout(50)
            assert await latex() == "", await latex()

        async def load_latex(src: str):
            await page.locator("#latex-input").fill(src)
            await page.locator("#btn-apply-latex").click()
            await page.wait_for_timeout(150)

        # The editing area is an editable surface, so browser text insertion
        # and input methods have an editable target and keep focus there.
        attrs = await mount.evaluate(
            "el => ({ce: el.getAttribute('contenteditable'), role: el.getAttribute('role'), tab: el.getAttribute('tabindex')})"
        )
        assert attrs == {"ce": "true", "role": "application", "tab": "0"}, attrs

        # Playwright keyboard text insertion (CDP Input.insertText) and undo/redo.
        await clear_editor()
        await page.keyboard.insert_text("x+1")
        await page.wait_for_timeout(120)
        assert await latex() == "x+1", await latex()
        state = await dom_state()
        assert state["active"] == "equation-editor" and state["stray"] == 0, state
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(100)
        assert await latex() == "", await latex()
        await page.keyboard.press("Control+y")
        await page.wait_for_timeout(100)
        assert await latex() == "x+1", await latex()

        # A multi-character word arrives as one edit and one undo step.
        await clear_editor()
        await page.keyboard.insert_text("sin x")
        await page.wait_for_timeout(120)
        assert await latex() == "sin\\ x", await latex()
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(100)
        assert await latex() == "", await latex()

        # Text inserted at an interior caret stays at the caret.
        await load_latex("a+b")
        await mount.focus()
        await page.keyboard.press("Home")
        await page.keyboard.press("ArrowRight")
        await cdp.send("Input.insertText", {"text": "c"})
        await page.wait_for_timeout(120)
        assert await latex() == "ac+b", await latex()
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(100)
        assert await latex() == "a+b", await latex()

        # Emoji and other non-ASCII characters are inserted as characters.
        await clear_editor()
        await cdp.send("Input.insertText", {"text": "😀"})
        await page.wait_for_timeout(120)
        assert await latex() == "😀", await latex()
        assert await page.evaluate("window.EquationEditor.api.doc.children[0].value") == "😀"
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(100)
        assert await latex() == "", await latex()

        # Inserted text containing the dead-key characters starts scripts,
        # and a dead-key composition commit does the same as the key press.
        await clear_editor()
        await cdp.send("Input.insertText", {"text": "x"})
        await cdp.send("Input.insertText", {"text": "^2"})
        await page.wait_for_timeout(120)
        assert await latex() == "x^{2}", await latex()
        await clear_editor()
        await cdp.send("Input.insertText", {"text": "x"})
        await cdp.send("Input.insertText", {"text": "_i"})
        await page.wait_for_timeout(120)
        assert await latex() == "x_{i}", await latex()

        await load_latex("x")
        await mount.focus()
        await page.keyboard.press("End")
        await cdp.send("Input.imeSetComposition", {"text": "^", "selectionStart": 1, "selectionEnd": 1})
        await page.wait_for_timeout(80)
        await cdp.send("Input.insertText", {"text": "^"})
        await page.wait_for_timeout(120)
        await page.keyboard.insert_text("2")
        await page.wait_for_timeout(120)
        assert await latex() == "x^{2}", await latex()

        # IME composition shows in the input anchor, does not change the AST
        # while composing, commits once and cancels cleanly.
        await clear_editor()
        await cdp.send("Input.imeSetComposition", {"text": "か", "selectionStart": 1, "selectionEnd": 1})
        await page.wait_for_timeout(100)
        mid = await dom_state()
        assert mid["composing"] and mid["anchor"] == "か", mid
        assert await latex() == "", await latex()
        await cdp.send("Input.imeSetComposition", {"text": "かな", "selectionStart": 2, "selectionEnd": 2})
        await page.wait_for_timeout(100)
        mid = await dom_state()
        assert mid["composing"] and mid["anchor"] == "かな", mid
        assert await latex() == "", await latex()
        await cdp.send("Input.insertText", {"text": "漢字"})
        await page.wait_for_timeout(150)
        assert await latex() == "漢字", await latex()
        end = await dom_state()
        assert not end["composing"] and end["anchor"] == "" and end["stray"] == 0, end
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(100)
        assert await latex() == "", await latex()

        # Synthetic composition events (no key presses) commit once.
        await clear_editor()
        cancelled = await page.evaluate(
            """() => {
              const m = document.getElementById('equation-editor');
              m.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true, data: '' }));
              m.dispatchEvent(new CompositionEvent('compositionupdate', { bubbles: true, data: 'に' }));
              m.dispatchEvent(new InputEvent('beforeinput', { bubbles: true, cancelable: false, inputType: 'insertCompositionText', data: 'に', isComposing: true }));
              m.dispatchEvent(new InputEvent('input', { bubbles: true, cancelable: false, inputType: 'insertCompositionText', data: 'に', isComposing: true }));
              const anchor = m.querySelector('.eqe-input-anchor');
              anchor.textContent = '\\u200bに';
              const during = window.EquationEditor.api.latex;
              m.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true, data: '' }));
              return during;
            }"""
        )
        assert cancelled == "", cancelled
        assert await latex() == "", await latex()
        committed = await page.evaluate(
            """() => {
              const m = document.getElementById('equation-editor');
              m.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true, data: '' }));
              m.dispatchEvent(new CompositionEvent('compositionupdate', { bubbles: true, data: '日' }));
              m.dispatchEvent(new InputEvent('beforeinput', { bubbles: true, cancelable: false, inputType: 'insertCompositionText', data: '日', isComposing: true }));
              m.dispatchEvent(new InputEvent('input', { bubbles: true, cancelable: false, inputType: 'insertCompositionText', data: '日', isComposing: true }));
              m.querySelector('.eqe-input-anchor').textContent = '\\u200b日';
              const during = window.EquationEditor.api.latex;
              m.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true, data: '日本' }));
              return during;
            }"""
        )
        assert committed == "", committed
        assert await latex() == "日本", await latex()

        # A composition text event without composition events is committed once.
        await clear_editor()
        lone = await page.evaluate(
            """() => {
              const m = document.getElementById('equation-editor');
              m.dispatchEvent(new InputEvent('beforeinput', { bubbles: true, cancelable: false, inputType: 'insertCompositionText', data: 'さ', isComposing: true }));
              m.dispatchEvent(new InputEvent('input', { bubbles: true, cancelable: false, inputType: 'insertCompositionText', data: 'さ', isComposing: true }));
              return window.EquationEditor.api.latex;
            }"""
        )
        assert lone == "さ", lone
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(100)
        assert await latex() == "", await latex()

        # A direct beforeinput InputEvent is handled at the caret.
        await clear_editor()
        prevented = await page.evaluate(
            """() => {
              const m = document.getElementById('equation-editor');
              const ev = new InputEvent('beforeinput', { bubbles: true, cancelable: true, inputType: 'insertText', data: 'pq' });
              m.dispatchEvent(ev);
              return ev.defaultPrevented;
            }"""
        )
        assert prevented is True
        assert await latex() == "pq", await latex()

        # execCommand and other environments that only deliver input events.
        await clear_editor()
        assert await page.evaluate("document.execCommand('insertText', false, 'ij')") is True
        await page.wait_for_timeout(120)
        assert await latex() == "ij", await latex()
        state = await dom_state()
        assert state["stray"] == 0 and state["active"] == "equation-editor", state

        await clear_editor()
        inserted = await page.evaluate(
            """() => {
              const m = document.getElementById('equation-editor');
              m.dispatchEvent(new InputEvent('input', { bubbles: true, cancelable: false, inputType: 'insertText', data: 'w' }));
              return window.EquationEditor.api.latex;
            }"""
        )
        assert inserted == "w", inserted

        # fill() replaces the equation as one undo step and fill('') clears it.
        await load_latex("a+b")
        await mount.fill("x+1")
        await page.wait_for_timeout(120)
        assert await latex() == "x+1", await latex()
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(120)
        assert await latex() == "a+b", await latex()
        await mount.fill("cd")
        await page.wait_for_timeout(120)
        assert await latex() == "cd", await latex()
        await mount.fill("")
        await page.wait_for_timeout(120)
        assert await latex() == "", await latex()
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(120)
        assert await latex() == "cd", await latex()

        # Ordinary key presses still work and still undo key by key.
        await clear_editor()
        await page.keyboard.type("a+1")
        await page.wait_for_timeout(120)
        assert await latex() == "a+1", await latex()
        await page.keyboard.press("Backspace")
        await page.wait_for_timeout(100)
        assert await latex() == "a+", await latex()
        await page.keyboard.press("Control+z")
        await page.wait_for_timeout(100)
        assert await latex() == "a+1", await latex()

        # Dead-key and input-method keydowns are not cancelled by the editor.
        dead = await page.evaluate(
            """() => {
              const m = document.getElementById('equation-editor');
              m.focus();
              const ev = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, key: 'Dead' });
              m.dispatchEvent(ev);
              const proc = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, key: 'Process', isComposing: true });
              m.dispatchEvent(proc);
              return [ev.defaultPrevented, proc.defaultPrevented];
            }"""
        )
        assert dead == [False, False], dead

        assert not errors, f"page errors: {errors}"
        assert not console_errors, f"console errors: {console_errors}"
        await browser.close()


def main():
    try:
        import playwright  # noqa: F401
    except Exception:
        print("SKIP: playwright not installed")
        return 0
    with running_server(ROOT, label="editor_text_input") as server:
        print(server_summary(server))
        try:
            asyncio.run(run(server.base))
        except Exception as exc:
            if "Executable doesn't exist" in str(exc) or "BrowserType.launch" in str(exc):
                print("SKIP: chromium not installed for Playwright:", exc)
                return 0
            raise
    print("E2E editor text input checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
