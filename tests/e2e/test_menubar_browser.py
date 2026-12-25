"""Browser checks for the application menu bar and document commands.

Opens the app in headless Chromium and exercises the File, Edit, View and Help
menus: command labels and shortcut hints, the document model (path, name,
unsaved state), New/Open/Close/Save/Save As with the desktop bridge and the
File System Access picker, the download fallback, printing, clipboard
commands, the Math Input Panel and Insert Symbol dialogs, View toggles, the
open-document list, keyboard navigation and the equation-editor focus window.
Screenshots are written under ``.work/screenshots/menubar``.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[2]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from server_support import running_server, show_palettes, server_summary  # noqa: E402

# Copy puts the Formularly equation on the clipboard: as text where the
# Windows clipboard bridge is missing, otherwise as Formularly's own data
# (no plain text, so Word pastes the object), read back through the service.
CLIPBOARD_READ = """async () => { let text = ""; try { text = await navigator.clipboard.readText(); } catch (e) { text = ""; } let latex = ""; try { const r = await fetch("/api/clipboard/equation"); const j = await r.json(); latex = String((j && j.payload && j.payload.latex) || ""); } catch (e) { latex = ""; } return { text, latex }; }"""


def clipboard_has(page, needle: str, timeout_ms: int = 3000) -> tuple[bool, str]:
    """Wait for a copy to reach the clipboard; the native copy finishes after the click returns."""
    waited = 0
    seen = {}
    while waited <= timeout_ms:
        seen = page.evaluate(CLIPBOARD_READ)
        if needle in seen.get("text", "") or needle in seen.get("latex", ""):
            return True, f"after {waited} ms"
        page.wait_for_timeout(100)
        waited += 100
    return False, f"after {timeout_ms} ms the clipboard held text={seen.get('text', '')!r} latex={seen.get('latex', '')!r}"


SHOTS = ROOT / ".work" / "screenshots" / "menubar"
SAMPLE_AST = {
    "type": "math",
    "children": [
        {"type": "char", "value": "a"},
        {"type": "char", "value": "="},
        {"type": "char", "value": "1"},
    ],
}


def run() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        print("Playwright is not installed — skipping menu bar browser checks.")
        return 0

    checks = 0

    def check(condition: bool, label: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            raise AssertionError(label)

    SHOTS.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="formularly-menubar-"))
    eqe_path = workdir / "opened.eqe"
    eqe_path.write_text(json.dumps({
        "format": "equation-editor",
        "version": 1,
        "title": "Opened sample",
        "latex": "a^2 + b^2 = c^2",
        "ast": SAMPLE_AST,
        "description": "Pythagoras",
    }), encoding="utf-8")
    tex_path = workdir / "opened.tex"
    tex_path.write_text("x^2 + y^2 = z^2", encoding="utf-8")

    with running_server(ROOT, label="menubar") as server:
        print(server_summary(server))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(
                service_workers="block",
                viewport={"width": 1560, "height": 1000},
                accept_downloads=True,
            )
            context.grant_permissions(["clipboard-read", "clipboard-write"])
            show_palettes(context)
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
            page.goto(server.base + "/", wait_until="load", timeout=60000)
            page.wait_for_function("() => window.Formularly && window.FormularlyMenu", timeout=10000)
            page.wait_for_selector(".template-btn", timeout=8000)
            page.wait_for_timeout(700)

            def menu_items(menu_id: str):
                return page.locator(f"#menubar-popup-{menu_id} .menubar-entry, #menubar-submenu-{menu_id} .menubar-entry").evaluate_all(
                    """els => els.map(e => ({
                        id: e.dataset.itemId,
                        label: e.querySelector('.menubar-label')?.textContent || '',
                        shortcut: e.querySelector('.menubar-shortcut')?.textContent || '',
                        role: e.getAttribute('role'),
                        checked: e.getAttribute('aria-checked'),
                        disabled: e.disabled,
                    }))"""
                )

            def open_menu(menu_id: str):
                button = page.locator(f"#menubar-button-{menu_id}")
                popup = page.locator(f"#menubar-popup-{menu_id}")
                if popup.count() == 0 or not popup.is_visible():
                    button.click()
                page.wait_for_selector(f"#menubar-popup-{menu_id}", timeout=3000)
                page.wait_for_timeout(120)

            def choose(menu_id: str, item_id: str):
                open_menu(menu_id)
                page.locator(f'#menubar-popup-{menu_id} [data-item-id="{item_id}"]').click()
                page.wait_for_timeout(250)

            def doc_state():
                return page.evaluate("() => window.Formularly.documentState()")

            # --- menu bar structure -----------------------------------------
            titles = page.locator("#menubar .menubar-button").all_inner_texts()
            for needed in ["File", "Edit", "View", "Help"]:
                check(needed in titles, f"menu bar has {needed}: {titles}")
            check(titles.index("File") < titles.index("Edit") < titles.index("View") < titles.index("Help"), f"menu order: {titles}")
            check(page.locator("#menubar").get_attribute("role") == "menubar", "menu bar has role menubar")

            # --- File menu ---------------------------------------------------
            open_menu("file")
            file_items = menu_items("file")
            check([item["label"] for item in file_items] == [
                "New", "Open…", "Close", "Save", "Save As…", "Print…", "Exit",
            ], f"file menu labels: {file_items}")
            file_shortcuts = {item["label"]: item["shortcut"] for item in file_items}
            check(file_shortcuts["New"] == "Ctrl+N", file_shortcuts)
            check(file_shortcuts["Open…"] == "Ctrl+O", file_shortcuts)
            check(file_shortcuts["Close"] == "Ctrl+F4", file_shortcuts)
            check(file_shortcuts["Save"] == "Ctrl+S", file_shortcuts)
            check(file_shortcuts["Save As…"] == "", file_shortcuts)
            check(file_shortcuts["Print…"] == "Ctrl+P", file_shortcuts)
            check(file_shortcuts["Exit"] == "Alt+F4", file_shortcuts)
            page.screenshot(path=str(SHOTS / "file-menu.png"))
            page.keyboard.press("Escape")
            page.wait_for_timeout(120)

            # --- Edit menu ---------------------------------------------------
            open_menu("edit")
            edit_items = menu_items("edit")
            edit_labels = [item["label"] for item in edit_items]
            check(edit_labels == [
                "Undo", "Redo", "Cut", "Copy", "Paste", "Clear",
                "Insert Symbol…", "Open Math Input Panel…", "Select All",
            ], f"edit menu labels: {edit_labels}")
            edit_map = {item["label"]: item for item in edit_items}
            check(edit_map["Undo"]["disabled"] and edit_map["Redo"]["disabled"], "undo/redo disabled with empty history")
            check(edit_map["Cut"]["shortcut"] == "Ctrl+X", edit_map["Cut"])
            check(edit_map["Copy"]["shortcut"] == "Ctrl+C", edit_map["Copy"])
            check(edit_map["Paste"]["shortcut"] == "Ctrl+V", edit_map["Paste"])
            check(edit_map["Open Math Input Panel…"]["shortcut"] == "Ctrl+Shift+M", edit_map)
            check(edit_map["Select All"]["shortcut"] == "Ctrl+A", edit_map)
            page.screenshot(path=str(SHOTS / "edit-menu.png"))
            page.keyboard.press("Escape")
            page.wait_for_timeout(120)

            # --- View menu and toggles --------------------------------------
            open_menu("view")
            view_items = menu_items("view")
            view_labels = [item["label"] for item in view_items]
            for label in ["Zoom", "Show All", "Show Nesting", "Symbol Palettes", "Template Palettes",
                          "Small Bar", "Large Tabbed Bar", "Small Tabbed Bar", "Toolbar", "Ruler",
                          "View in Wolfram Alpha", "Open documents"]:
                check(label in view_labels, f"view menu has {label}: {view_labels}")
            view_map = {item["label"]: item for item in view_items}
            check(view_map["Show All"]["shortcut"] == "Ctrl+Shift+Y", view_map["Show All"])
            check(view_map["Show Nesting"]["shortcut"] == "Ctrl+Shift+N", view_map["Show Nesting"])
            check(view_map["Symbol Palettes"]["shortcut"] == "Ctrl+Alt+K", view_map)
            check(view_map["Template Palettes"]["shortcut"] == "Ctrl+Alt+T", view_map)
            check(view_map["Small Bar"]["shortcut"] == "Ctrl+Alt+F", view_map)
            check(view_map["Large Tabbed Bar"]["shortcut"] == "Ctrl+Alt+L", view_map)
            check(view_map["Small Tabbed Bar"]["shortcut"] == "Ctrl+Alt+S", view_map)
            check(view_map["Toolbar"]["shortcut"] == "Ctrl+Alt+B", view_map)
            check(view_map["Ruler"]["shortcut"] == "Ctrl+Alt+R", view_map)
            check(view_map["Symbol Palettes"]["role"] == "menuitemcheckbox" and view_map["Symbol Palettes"]["checked"] == "true", view_map["Symbol Palettes"])
            check(view_map["Small Tabbed Bar"]["checked"] == "false", view_map["Small Tabbed Bar"])
            page.screenshot(path=str(SHOTS / "view-menu.png"))

            # Zoom submenu
            page.locator('#menubar-popup-view [data-item-id="view-zoom"]').click()
            page.wait_for_selector("#menubar-submenu-view-zoom", timeout=3000)
            page.wait_for_timeout(120)
            zoom_items = menu_items("view-zoom")
            zoom_labels = [item["label"] for item in zoom_items]
            check("100%" in zoom_labels and "150%" in zoom_labels and "200%" in zoom_labels and "300%" in zoom_labels and "Other…" in zoom_labels, zoom_labels)
            page.screenshot(path=str(SHOTS / "view-zoom-submenu.png"))
            page.locator('#menubar-submenu-view-zoom [data-item-id="view-zoom-150"]').click()
            page.wait_for_timeout(250)
            check(page.locator("#zoom-label").inner_text() == "150%", page.locator("#zoom-label").inner_text())
            # Reset through the submenu
            open_menu("view")
            page.locator('#menubar-popup-view [data-item-id="view-zoom"]').click()
            page.wait_for_selector("#menubar-submenu-view-zoom", timeout=3000)
            page.locator('#menubar-submenu-view-zoom [data-item-id="view-zoom-reset"]').click()
            page.wait_for_timeout(200)
            check(page.locator("#zoom-label").inner_text() == "100%", page.locator("#zoom-label").inner_text())
            # Other zoom dialog
            open_menu("view")
            page.locator('#menubar-popup-view [data-item-id="view-zoom"]').click()
            page.wait_for_selector("#menubar-submenu-view-zoom", timeout=3000)
            page.locator('#menubar-submenu-view-zoom [data-item-id="view-zoom-other"]').click()
            page.wait_for_timeout(200)
            check(page.locator("#modal-title").inner_text() == "Zoom", page.locator("#modal-title").inner_text())
            page.locator("#zoom-other-value").fill("120")
            page.locator("#zoom-other-apply").click()
            page.wait_for_timeout(200)
            check(page.locator("#zoom-label").inner_text() == "120%", page.locator("#zoom-label").inner_text())

            # Show Nesting and Show All
            choose("view", "view-show-nesting")
            check(page.locator(".eqe-nesting-rect").count() >= 1, "show nesting draws slot rectangles")
            page.screenshot(path=str(SHOTS / "view-show-nesting.png"))
            page.locator("#latex-input").fill("x\\quad y")
            page.locator("#btn-apply-latex").click()
            page.wait_for_timeout(300)
            choose("view", "view-show-all")
            check(page.locator(".eqe-showall-mark").count() >= 1, "show all marks explicit spaces")
            page.screenshot(path=str(SHOTS / "view-show-all.png"))

            # Visibility toggles
            toggle_cases = [
                ("view-symbol-palettes", "#symbol-palette", "Symbol Palettes"),
                ("view-template-palettes", "#template-palette", "Template Palettes"),
                ("view-small-bar", "#classic-toolbar .classic-toolbar > .mt-smallbar", "Small Bar"),
                ("view-large-tabbed-bar", "#classic-toolbar .mt-tabbed", "Large Tabbed Bar"),
                ("view-small-tabbed-bar", "#classic-toolbar .mt-tab-panel", "Small Tabbed Bar"),
                ("view-toolbar", ".editor-toolbar", "Toolbar"),
                ("view-ruler", "#ruler", "Ruler"),
            ]
            for item_id, selector, label in toggle_cases:
                before = page.locator(selector).is_hidden()
                choose("view", item_id)
                after = page.locator(selector).is_hidden()
                check(before != after, f"{label} toggle changes visibility ({before} -> {after})")
                choose("view", item_id)
                restored = page.locator(selector).is_hidden()
                check(restored == before, f"{label} toggle restores visibility")
            # The small tabbed bar is the compact form of the one tabbed bar:
            # tabs stay, the expression pictures go.
            choose("view", "view-small-tabbed-bar")
            check(page.locator("#classic-toolbar .mt-tabs").is_visible(), "small tabbed bar keeps the tabs")
            check(page.locator("#classic-toolbar .mt-tab-panel").is_hidden(), "small tabbed bar hides the expression pictures")
            page.keyboard.press("Control+Alt+s")
            page.wait_for_timeout(180)
            check(page.locator("#classic-toolbar .mt-tab-panel").is_visible(), "Ctrl+Alt+S turns the small tabbed bar off again")
            page.screenshot(path=str(SHOTS / "main-window.png"))

            # Keyboard toggles
            page.locator("#equation-editor").click()
            for combo, selector in [
                ("Control+Alt+k", "#symbol-palette"), ("Control+Alt+t", "#template-palette"),
                ("Control+Alt+f", "#classic-toolbar .classic-toolbar > .mt-smallbar"), ("Control+Alt+l", "#classic-toolbar .mt-tabbed"),
                ("Control+Alt+b", ".editor-toolbar"), ("Control+Alt+r", "#ruler"),
            ]:
                before = page.locator(selector).is_hidden()
                page.keyboard.press(combo)
                page.wait_for_timeout(120)
                after = page.locator(selector).is_hidden()
                check(before != after, f"{combo} toggles {selector}")
                page.keyboard.press(combo)
                page.wait_for_timeout(120)
                check(page.locator(selector).is_hidden() == before, f"{combo} restores {selector}")
            page.keyboard.press("Control+Shift+n")
            page.wait_for_timeout(200)
            check(page.locator(".eqe-nesting-rect").count() == 0, "Ctrl+Shift+N hides nesting")
            page.keyboard.press("Control+Shift+y")
            page.wait_for_timeout(200)
            check(page.locator(".eqe-showall-mark").count() == 0, "Ctrl+Shift+Y hides space marks")
            page.keyboard.press("Control+Shift+n")
            page.keyboard.press("Control+Shift+y")
            page.wait_for_timeout(200)

            # View in Wolfram Alpha
            page.locator("#latex-input").fill("x^2+1")
            page.locator("#btn-apply-latex").click()
            page.wait_for_timeout(250)
            with context.expect_page() as popup_info:
                open_menu("view")
                page.locator('#menubar-popup-view [data-item-id="view-wolfram"]').click()
            popup = popup_info.value
            check("wolframalpha.com/input" in popup.url, popup.url)
            check("x%5E" in popup.url and popup.url.endswith("1"), popup.url)
            popup.close()

            # --- Document model: New, dirty state, open documents list --------
            page.locator("#menubar-button-file").click()
            page.locator('#menubar-popup-file [data-item-id="app-new"]').click()
            page.wait_for_timeout(300)
            state = doc_state()
            check(state["title"] == "Untitled equation" and state["dirty"] is False, state)
            check(page.locator("#doc-title").input_value() == "Untitled equation", "new document title")
            check(page.locator("#latex-input").input_value() == "", "new document is empty")
            page.locator("#equation-editor").click()
            page.keyboard.type("x=1")
            page.wait_for_timeout(350)
            state = doc_state()
            check(state["dirty"] is True, state)
            check("Unsaved changes" in page.locator("#save-state").inner_text(), page.locator("#save-state").inner_text())
            check("•" in page.title(), page.title())
            # Undo label becomes active and enabled
            open_menu("edit")
            edit_after_type = {item["label"]: item for item in menu_items("edit")}
            check("Undo" in edit_after_type and not edit_after_type["Undo"]["disabled"], edit_after_type.get("Undo"))
            page.keyboard.press("Escape")
            page.wait_for_timeout(100)

            # Open documents list shows both documents and switches between them
            open_menu("view")
            docs = page.locator('#menubar-popup-view [data-item-id^="open-doc-"]').evaluate_all(
                "els => els.map(e => ({id: e.dataset.itemId, label: e.querySelector('.menubar-label').textContent, checked: e.getAttribute('aria-checked')}))"
            )
            check(len(docs) == 2, docs)
            active_docs = [item for item in docs if item["checked"] == "true"]
            check(len(active_docs) == 1 and "•" in active_docs[0]["label"], docs)
            other_doc = [item for item in docs if item["id"] != active_docs[0]["id"]][0]
            check("•" in other_doc["label"], "previous document keeps its unsaved mark")
            page.locator(f'#menubar-popup-view [data-item-id="{other_doc["id"]}"]').click()
            page.wait_for_timeout(250)
            check(page.locator("#doc-title").input_value() == "Quadratic formula", page.locator("#doc-title").input_value())
            check(doc_state()["dirty"] is True, "switching back keeps the document unsaved")
            open_menu("view")
            page.locator(f'#menubar-popup-view [data-item-id="{active_docs[0]["id"]}"]').click()
            page.wait_for_timeout(250)
            check(page.locator("#latex-input").input_value() == "x=1", page.locator("#latex-input").input_value())
            check(doc_state()["dirty"] is True, "switching forward restores the edited document")

            # --- Save As through the desktop bridge ---------------------------
            page.evaluate("""() => {
              window.__bridge = { dialogs: [], writes: [] };
              window.formularlyDesktop = {
                saveFileDialog: async options => {
                  window.__bridge.dialogs.push(options);
                  return { path: '/home/user/math/quadratic.eqe', name: 'quadratic.eqe', written: true };
                },
                writeFile: async (path, contents) => { window.__bridge.writes.push([path, contents]); },
                openFileDialog: async () => ({ canceled: true }),
                print: () => { window.__bridge.printed = (window.__bridge.printed || 0) + 1; },
                exit: () => { window.__bridge.exited = true; },
              };
              return true;
            }""")
            choose("file", "app-save-as")
            page.wait_for_timeout(250)
            state = doc_state()
            check(state["name"] == "quadratic.eqe" and state["path"] == "/home/user/math/quadratic.eqe", state)
            check(state["method"] == "native" and state["dirty"] is False, state)
            bridge_info = page.evaluate("() => ({dialogs: window.__bridge.dialogs.map(d => ({title: d.title, suggestedName: d.suggestedName, contents: d.contents})), writes: window.__bridge.writes})")
            check(len(bridge_info["dialogs"]) == 1, bridge_info)
            check(bridge_info["dialogs"][0]["suggestedName"].endswith(".eqe"), bridge_info["dialogs"][0]["suggestedName"])
            saved_payload = json.loads(bridge_info["dialogs"][0]["contents"])
            check(saved_payload["title"] == "Untitled equation", saved_payload["title"])
            check("x=1" in saved_payload["latex"], saved_payload["latex"])
            check(saved_payload["ast"]["children"], saved_payload["ast"])
            check(len(bridge_info["writes"]) == 0, "written result skips writeFile")
            check("Saved" in page.locator("#save-state").inner_text(), page.locator("#save-state").inner_text())

            # Save reuses the chosen path through writeFile
            page.locator("#equation-editor").click()
            page.keyboard.press("End")
            page.keyboard.type("+2")
            page.wait_for_timeout(250)
            page.keyboard.press("Control+s")
            page.wait_for_timeout(350)
            bridge_info = page.evaluate("() => ({dialogs: window.__bridge.dialogs.length, writes: window.__bridge.writes.map(w => w[0]), last: window.__bridge.writes.at(-1)?.[1] || ''})")
            check(bridge_info["dialogs"] == 1, "Save does not reopen the dialog once a path is known")
            check(bridge_info["writes"] == ["/home/user/math/quadratic.eqe"], bridge_info)
            check("+2" in bridge_info["last"], "Save writes the edited document")

            # Cancelled Save As keeps the document dirty
            page.evaluate("""() => {
              window.formularlyDesktop.saveFileDialog = async () => ({ canceled: true });
              return true;
            }""")
            page.locator("#equation-editor").click()
            page.keyboard.type("z")
            page.wait_for_timeout(250)
            choose("file", "app-save-as")
            check(doc_state()["dirty"] is True, "cancelled save keeps unsaved state")
            check("Save cancelled" in page.evaluate("() => [...document.querySelectorAll('.toast')].map(t => t.textContent).join(' | ')"), "cancel is announced")

            # --- Save As through File System Access ---------------------------
            page.evaluate("""() => {
              delete window.formularlyDesktop;
              window.__fsa = { pickers: [], writes: [] };
              window.showSaveFilePicker = async options => {
                window.__fsa.pickers.push({ suggestedName: options.suggestedName, types: options.types });
                return {
                  name: 'browser-saved.eqe',
                  createWritable: async () => ({
                    write: async contents => { window.__fsa.writes.push(contents); },
                    close: async () => {},
                  }),
                };
              };
              return true;
            }""")
            choose("file", "app-save-as")
            page.wait_for_timeout(300)
            state = doc_state()
            check(state["name"] == "browser-saved.eqe" and state["method"] == "fs-access" and state["dirty"] is False, state)
            fsa = page.evaluate("() => ({pickers: window.__fsa.pickers.length, writes: window.__fsa.writes, types: window.__fsa.pickers[0].types})")
            check(fsa["pickers"] == 1 and len(fsa["writes"]) == 1, fsa)
            check(".eqe" in fsa["types"][0]["accept"]["application/json"], fsa["types"])
            check("z" in fsa["writes"][0], "picker received the edited document")
            # Save again without a dialog via the stored handle
            page.locator("#equation-editor").click()
            page.keyboard.type("!")
            page.wait_for_timeout(250)
            page.keyboard.press("Control+s")
            page.wait_for_timeout(300)
            fsa = page.evaluate("() => ({pickers: window.__fsa.pickers.length, writes: window.__fsa.writes.length})")
            check(fsa == {"pickers": 1, "writes": 2}, fsa)

            # Picker cancel
            page.evaluate("""() => {
              window.showSaveFilePicker = async () => { const error = new Error('aborted'); error.name = 'AbortError'; throw error; };
              return true;
            }""")
            page.locator("#equation-editor").click()
            page.keyboard.type("?")
            page.wait_for_timeout(250)
            choose("file", "app-save-as")
            check(doc_state()["dirty"] is True, "picker cancel keeps unsaved state")

            # --- Download fallback --------------------------------------------
            page.evaluate("() => { window.showSaveFilePicker = undefined; return true; }")
            with page.expect_download() as download_info:
                choose("file", "app-save-as")
            download = download_info.value
            check(download.suggested_filename.endswith(".eqe"), download.suggested_filename)
            page.wait_for_timeout(200)
            state = doc_state()
            check(state["method"] == "download" and state["dirty"] is False, state)
            toasts = page.evaluate("() => [...document.querySelectorAll('.toast')].map(t => t.textContent).join(' | ')")
            check("Downloads folder" in toasts, toasts)

            # --- Edit commands: select all, copy, cut, paste, clear -----------
            # Start from a clean, known document.
            page.locator("#equation-editor").click()
            page.keyboard.press("Control+a")
            page.keyboard.press("Delete")
            page.wait_for_timeout(150)
            page.keyboard.type("a+1")
            page.wait_for_timeout(300)
            page.keyboard.press("Control+a")
            page.wait_for_timeout(200)
            check(page.locator(".eqe-selection-layer rect").count() >= 1, "Ctrl+A selects the equation")
            choose("edit", "edit-copy")
            found, detail = clipboard_has(page, "a+1")
            print(f"Edit > Copy reached the clipboard: {found} ({detail})")
            check(found, f"Edit > Copy puts the equation on the clipboard ({detail})")
            choose("edit", "edit-clear")
            check(page.locator("#latex-input").input_value() == "", "Clear empties the equation")
            page.locator("#equation-editor").click()
            choose("edit", "edit-paste")
            page.wait_for_timeout(200)
            check("a+1" in page.locator("#latex-input").input_value(), page.locator("#latex-input").input_value())
            page.locator("#equation-editor").click()
            page.keyboard.press("Control+a")
            page.wait_for_timeout(150)
            choose("edit", "edit-cut")
            check(page.locator("#latex-input").input_value() == "", "Cut empties the selected equation")
            page.locator("#equation-editor").click()
            choose("edit", "edit-paste")
            page.wait_for_timeout(200)
            check("a+1" in page.locator("#latex-input").input_value(), page.locator("#latex-input").input_value())

            # Toolbar copy/cut/paste shortcuts
            page.locator("#equation-editor").click()
            page.keyboard.press("Control+a")
            page.wait_for_timeout(150)
            page.keyboard.press("Control+c")
            page.wait_for_timeout(200)
            found, detail = clipboard_has(page, "a+1")
            print(f"Ctrl+C reached the clipboard: {found} ({detail})")
            check(found, f"Ctrl+C copies the selection ({detail})")
            page.keyboard.press("Control+x")
            page.wait_for_timeout(200)
            check(page.locator("#latex-input").input_value() == "", "Ctrl+X cuts the selection")
            page.keyboard.press("Control+v")
            page.wait_for_timeout(250)
            check("a+1" in page.locator("#latex-input").input_value(), "Ctrl+V pastes the clipboard")

            # Undo / redo via menu and shortcuts
            page.locator("#equation-editor").click()
            page.wait_for_timeout(100)
            page.keyboard.press("Control+z")
            page.wait_for_timeout(200)
            check(page.locator("#latex-input").input_value() == "", "Ctrl+Z undoes")
            page.keyboard.press("Control+y")
            page.wait_for_timeout(200)
            check("a+1" in page.locator("#latex-input").input_value(), "Ctrl+Y redoes")

            # --- Insert Symbol dialog -----------------------------------------
            choose("edit", "edit-insert-symbol")
            check(page.locator("#modal-title").inner_text() == "Insert Symbol", page.locator("#modal-title").inner_text())
            check(page.locator("#insert-symbol-grid .insert-symbol-btn").count() > 50, "symbol dialog lists symbols")
            page.locator("#insert-symbol-view").select_option("description")
            page.locator("#insert-symbol-description").fill("alpha")
            page.wait_for_timeout(250)
            alpha = page.locator('#insert-symbol-grid [data-symbol="α"]').first
            check(alpha.get_attribute("data-symbol") == "α", alpha.get_attribute("data-symbol"))
            page.screenshot(path=str(SHOTS / "insert-symbol-dialog.png"))
            alpha.click()
            page.wait_for_timeout(150)
            page.locator('[data-symbol-action="insert"]').click()
            page.wait_for_timeout(250)
            check("\\alpha" in page.locator("#latex-input").input_value(), page.locator("#latex-input").input_value())
            check(page.locator("#modal-backdrop").is_visible(), "symbol dialog stays open after inserting")
            page.locator('[data-symbol-action="close"]').click()
            page.wait_for_timeout(200)
            check(page.locator("#modal-backdrop").is_hidden(), "Close ends the symbol dialog")

            # --- Math Input Panel ---------------------------------------------
            choose("edit", "edit-math-input")
            check(page.locator("#modal-title").inner_text() == "Math Input Panel", page.locator("#modal-title").inner_text())
            page.locator("#mip-text").fill("\\frac{1}{2}")
            page.wait_for_timeout(200)
            check(page.locator("#mip-preview svg").count() == 1, "Math Input Panel shows a preview")
            page.screenshot(path=str(SHOTS / "math-input-panel.png"))
            page.locator("#mip-insert").click()
            page.wait_for_timeout(250)
            check("\\frac{1}{2}" in page.locator("#latex-input").input_value(), page.locator("#latex-input").input_value())
            check(page.locator("#modal-backdrop").is_hidden(), "Math Input Panel closes after inserting")

            # --- Print ----------------------------------------------------------
            page.evaluate("() => { window.__printed = 0; window.print = () => { window.__printed += 1; }; return true; }")
            choose("file", "app-print")
            check(page.evaluate("window.__printed") == 1, "Print calls window.print once")
            page.emulate_media(media="print")
            print_style = page.evaluate("""() => ({
                menubar: getComputedStyle(document.querySelector('#menubar')).display,
                topbar: getComputedStyle(document.querySelector('.topbar')).display,
                palette: getComputedStyle(document.querySelector('.palette-panel')).display,
                editor: getComputedStyle(document.querySelector('#equation-editor')).display,
                card: getComputedStyle(document.querySelector('.editor-card')).display,
            })""")
            check(print_style["menubar"] == "none" and print_style["topbar"] == "none" and print_style["palette"] == "none", print_style)
            check(print_style["editor"] != "none" and print_style["card"] != "none", print_style)
            page.emulate_media(media="screen")
            page.keyboard.press("Control+p")
            page.wait_for_timeout(200)
            check(page.evaluate("window.__printed") == 2, "Ctrl+P prints")
            page.evaluate("""() => {
              window.formularlyDesktop = { print: () => { window.__nativePrinted = (window.__nativePrinted || 0) + 1; }, saveFileDialog: async () => ({ canceled: true }), exit: () => { window.__exited = true; } };
              return true;
            }""")
            choose("file", "app-print")
            check(page.evaluate("window.__nativePrinted") == 1, "native print hook is used when present")

            # --- Open files -----------------------------------------------------
            page.locator("#file-input").set_input_files(str(eqe_path))
            page.wait_for_timeout(400)
            state = doc_state()
            check(state["name"] == "opened.eqe" and state["title"] == "Opened sample" and state["dirty"] is False, state)
            check(page.locator("#doc-title").input_value() == "Opened sample", page.locator("#doc-title").input_value())
            check(page.locator("#alt-text").input_value() == "Pythagoras", page.locator("#alt-text").input_value())
            page.locator("#file-input").set_input_files(str(tex_path))
            page.wait_for_timeout(400)
            check("x^{2}" in page.locator("#latex-input").input_value(), page.locator("#latex-input").input_value())
            # Open through the desktop bridge
            page.evaluate("""() => {
              window.formularlyDesktop = {
                openFileDialog: async () => ({ name: 'bridge.eqe', path: '/docs/bridge.eqe', text: JSON.stringify({ format: 'equation-editor', version: 1, title: 'Bridge doc', latex: 'z=3', ast: { type: 'math', children: [{ type: 'char', value: 'z' }, { type: 'char', value: '=' }, { type: 'char', value: '3' }] } }) }),
                saveFileDialog: async () => ({ canceled: true }),
              };
              return true;
            }""")
            choose("file", "app-open")
            page.wait_for_timeout(400)
            state = doc_state()
            check(state["name"] == "bridge.eqe" and state["path"] == "/docs/bridge.eqe" and state["title"] == "Bridge doc", state)
            check(page.locator("#doc-title").input_value() == "Bridge doc", "bridge open sets the title")

            # --- Close, unsaved-changes dialog and Save-and-close --------------
            page.evaluate("() => { delete window.formularlyDesktop; return true; }")
            page.locator("#equation-editor").click()
            page.keyboard.type("5")
            page.wait_for_timeout(250)
            before_count = page.evaluate("() => window.Formularly.documents.size")
            page.keyboard.press("Control+F4")
            page.wait_for_selector("#unsaved-save", timeout=3000)
            check(page.locator("#modal-title").inner_text() == "Save changes?", page.locator("#modal-title").inner_text())
            page.locator("#unsaved-cancel").click()
            page.wait_for_timeout(200)
            check(page.evaluate("() => window.Formularly.documents.size") == before_count, "cancel keeps the document open")
            check(doc_state()["dirty"] is True, "cancel keeps the document unsaved")
            closed_id = doc_state()["id"]
            page.locator("#menubar-button-file").click()
            page.locator('#menubar-popup-file [data-item-id="app-close"]').click()
            page.wait_for_selector("#unsaved-discard", timeout=3000)
            page.locator("#unsaved-discard").click()
            page.wait_for_timeout(300)
            state = doc_state()
            check(state["id"] != closed_id, "discard closes the document")
            check(page.evaluate("(id) => !window.Formularly.documents.list().some(entry => entry.id === id)", closed_id), "closed document leaves the open list")
            check(page.evaluate("() => window.Formularly.documents.size") == before_count - 1, "remaining documents stay open")
            # Closing with Save stores the equation and returns to another open document.
            page.evaluate("""() => {
              window.__saved = [];
              window.formularlyDesktop = {
                saveFileDialog: async options => { window.__saved.push(options); return { path: '/tmp/saved.eqe', name: 'saved.eqe', written: true }; },
              };
              return true;
            }""")
            choose("file", "app-new")
            page.locator("#equation-editor").click()
            page.keyboard.type("7")
            page.wait_for_timeout(250)
            saved_doc_id = doc_state()["id"]
            page.locator("#menubar-button-file").click()
            page.locator('#menubar-popup-file [data-item-id="app-close"]').click()
            page.wait_for_selector("#unsaved-save", timeout=3000)
            page.locator("#unsaved-save").click()
            page.wait_for_timeout(400)
            check(page.locator("#modal-backdrop").is_hidden(), "save-and-close closes the dialog")
            check(len(page.evaluate("window.__saved")) == 1, "Save in the close dialog writes the file")
            check(doc_state()["id"] != saved_doc_id, "saved document closes after saving")
            # Start from a clean untitled document for the exit checks below.
            choose("file", "app-new")
            page.evaluate("""() => {
              const active = window.Formularly.documentState()?.id;
              for (const entry of window.Formularly.documents.list()) {
                if (entry.id !== active) window.Formularly.documents.markClean(entry.id);
              }
              return true;
            }""")

            # --- Exit -----------------------------------------------------------
            page.evaluate("() => { delete window.formularlyDesktop; window.__closed = 0; window.close = () => { window.__closed += 1; }; return true; }")
            page.locator("#equation-editor").click()
            page.keyboard.type("q")
            page.wait_for_timeout(250)
            choose("file", "app-exit")
            page.wait_for_selector("#unsaved-cancel", timeout=3000)
            page.locator("#unsaved-cancel").click()
            page.wait_for_timeout(200)
            check(page.evaluate("window.__closed") == 0, "cancelling exit keeps the window")
            page.locator("#menubar-button-file").click()
            page.locator('#menubar-popup-file [data-item-id="app-exit"]').click()
            page.wait_for_selector("#unsaved-discard", timeout=3000)
            page.locator("#unsaved-discard").click()
            page.wait_for_timeout(400)
            check(page.evaluate("window.__closed") == 1, "exit asks the browser window to close")
            exit_toast = page.evaluate("() => [...document.querySelectorAll('.toast')].map(t => t.textContent).join(' | ')")
            check("does not allow a page to close itself" in exit_toast, exit_toast)
            page.evaluate("""() => {
              window.formularlyDesktop = { exit: async () => { window.__exited = true; return true; }, saveFileDialog: async () => ({ canceled: true }) };
              return true;
            }""")
            choose("file", "app-exit")
            if page.locator("#unsaved-discard").count() and page.locator("#unsaved-discard").is_visible():
                page.locator("#unsaved-discard").click()
                page.wait_for_timeout(250)
            check(page.evaluate("window.__exited") is True, "desktop exit hook is used")
            page.evaluate("() => { delete window.formularlyDesktop; return true; }")

            # beforeunload warns when a document is dirty
            page.locator("#equation-editor").click()
            page.keyboard.type("w")
            page.wait_for_timeout(250)
            prevented = page.evaluate("() => { const event = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(event); return event.defaultPrevented; }")
            check(prevented is True, "beforeunload warns about unsaved changes")

            # --- Help menu ------------------------------------------------------
            help_titles = {
                "help-topics": "Help & quick reference",
                "help-shortcuts": "Keyboard shortcuts",
                "help-office": "Word, PowerPoint & desktop integration",
                "help-about": "About Formularly",
            }
            open_menu("help")
            help_labels = [item["label"] for item in menu_items("help")]
            for label in ["Formularly Help", "Keyboard Shortcuts", "Word & PowerPoint Setup", "About Formularly"]:
                check(label in help_labels, f"help menu has {label}: {help_labels}")
            page.screenshot(path=str(SHOTS / "help-menu.png"))
            page.keyboard.press("Escape")
            page.wait_for_timeout(120)
            for item_id, expected in help_titles.items():
                choose("help", item_id)
                check(page.locator("#modal-title").inner_text() == expected, f"{item_id} opens {expected}")
                if item_id == "help-about":
                    page.screenshot(path=str(SHOTS / "about-dialog.png"))
                page.locator("#modal-close").click()
                page.wait_for_timeout(150)

            # --- External menu suite compatibility ------------------------------
            page.evaluate("""() => {
              window.__extraRuns = [];
              window.FormularlyMenu.registerSuite({ menus: [
                { id: 'extra', label: 'Extra', items: () => [
                  { id: 'extra-run', label: 'Run me', run: () => window.__extraRuns.push('run'), enabled: () => true },
                  { id: 'extra-off', label: 'Unavailable', run: () => window.__extraRuns.push('off'), enabled: () => false },
                  { id: 'extra-check', label: 'Checked', type: 'check', checked: () => true, run: () => window.__extraRuns.push('check') },
                  { id: 'extra-sub', label: 'More', submenu: () => [{ id: 'extra-sub-item', label: 'Sub item', run: () => window.__extraRuns.push('sub') }] },
                ] },
              ] });
              return true;
            }""")
            page.wait_for_timeout(150)
            check("Extra" in page.locator("#menubar .menubar-button").all_inner_texts(), "external menu suite registers")
            open_menu("extra")
            extra_items = {item["label"]: item for item in menu_items("extra")}
            check(extra_items["Unavailable"]["disabled"] is True, extra_items)
            check(extra_items["Checked"]["role"] == "menuitemcheckbox" and extra_items["Checked"]["checked"] == "true", extra_items)
            page.locator('#menubar-popup-extra [data-item-id="extra-run"]').click()
            page.wait_for_timeout(150)
            check(page.evaluate("window.__extraRuns") == ["run"], "external run handler executes")
            open_menu("extra")
            page.locator('#menubar-popup-extra [data-item-id="extra-sub"]').click()
            page.wait_for_timeout(150)
            page.locator('#menubar-submenu-extra-sub [data-item-id="extra-sub-item"]').click()
            page.wait_for_timeout(150)
            check(page.evaluate("window.__extraRuns") == ["run", "sub"], "external submenu executes")
            page.evaluate("() => { window.FormularlyMenu.unregisterMenu('extra'); return true; }")
            check("Extra" not in page.locator("#menubar .menubar-button").all_inner_texts(), "external menu unregisters")

            # Clicking one menu title while another menu is open switches to it
            page.locator("#menubar-button-file").click()
            page.wait_for_timeout(120)
            page.locator("#menubar-button-edit").click()
            page.wait_for_timeout(180)
            check(page.locator("#menubar-popup-edit").is_visible(), "clicking another menu title shows that menu")
            check(page.locator("#menubar-popup-file").count() == 0, "the previous popup closes")
            page.keyboard.press("Escape")
            page.wait_for_timeout(120)

            # --- Menu keyboard navigation --------------------------------------
            page.locator("#menubar-button-file").focus()
            page.keyboard.press("ArrowDown")
            page.wait_for_timeout(120)
            check(page.evaluate("() => document.activeElement?.dataset?.itemId") == "app-new", "ArrowDown opens and focuses the first command")
            page.keyboard.press("ArrowDown")
            page.wait_for_timeout(100)
            check(page.evaluate("() => document.activeElement?.dataset?.itemId") == "app-open", "ArrowDown moves to the next command")
            page.keyboard.press("End")
            page.wait_for_timeout(100)
            check(page.evaluate("() => document.activeElement?.dataset?.itemId") == "app-exit", "End jumps to the last command")
            page.keyboard.press("Home")
            page.wait_for_timeout(100)
            check(page.evaluate("() => document.activeElement?.dataset?.itemId") == "app-new", "Home jumps to the first command")
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(150)
            check(page.evaluate("() => window.FormularlyMenu.openMenuId()") == "edit", "ArrowRight switches to the next menu")
            page.keyboard.press("Escape")
            page.wait_for_timeout(150)
            check(page.evaluate("() => window.FormularlyMenu.isOpen()") is False, "Escape closes the menu")
            check(page.evaluate("() => document.activeElement?.id") == "menubar-button-edit", "Escape returns focus to the menu button")
            # Submenu keyboard open and close
            page.locator("#menubar-button-view").click()
            page.wait_for_timeout(150)
            check(page.evaluate("() => document.activeElement?.dataset?.itemId") == "view-zoom", "View opens on its first command")
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(150)
            check(page.locator("#menubar-submenu-view-zoom").is_visible(), "ArrowRight opens the Zoom submenu")
            page.keyboard.press("ArrowLeft")
            page.wait_for_timeout(120)
            check(page.locator("#menubar-submenu-view-zoom").count() == 0, "ArrowLeft closes the submenu")
            page.keyboard.press("Escape")
            page.wait_for_timeout(150)
            # Enter activates the focused command
            page.locator("#menubar-button-help").click()
            page.wait_for_timeout(120)
            page.keyboard.press("Enter")
            page.wait_for_timeout(250)
            check(page.locator("#modal-title").inner_text() == "Help & quick reference", "Enter runs the focused command")
            page.locator("#modal-close").click()
            page.wait_for_timeout(150)

            # --- Equation editor focus window ----------------------------------
            focus_page = context.new_page()
            focus_errors: list[str] = []
            focus_page.on("pageerror", lambda exc: focus_errors.append(str(exc)))
            focus_page.goto(server.base + "/?focus=equation", wait_until="load", timeout=60000)
            focus_page.wait_for_function("() => window.Formularly && window.FormularlyMenu", timeout=10000)
            focus_page.wait_for_timeout(600)
            focus_info = focus_page.evaluate("""() => ({
                focus: document.documentElement.dataset.focusTool,
                focusWindow: document.documentElement.classList.contains('focus-window'),
                menus: [...document.querySelectorAll('#menubar .menubar-button')].map(b => b.textContent),
                topbar: getComputedStyle(document.querySelector('.topbar')).display,
                palette: getComputedStyle(document.querySelector('.palette-panel')).display,
                liveLatex: getComputedStyle(document.querySelector('.live-latex-card')).display,
                context: getComputedStyle(document.querySelector('.context-panel')).display,
                editorVisible: !!document.querySelector('#equation-editor svg'),
            })""")
            check(focus_info["focus"] == "equation" and focus_info["focusWindow"], focus_info)
            # The palettes follow View > Template/Symbol Palettes; this page shows them (show_palettes).
            check(focus_info["topbar"] == "none" and focus_info["palette"] != "none" and focus_info["liveLatex"] != "none" and focus_info["context"] == "none", focus_info)
            check(focus_info["editorVisible"] and "File" in focus_info["menus"] and "Help" in focus_info["menus"], focus_info)
            focus_page.locator("#menubar-button-file").click()
            focus_page.wait_for_timeout(200)
            check(focus_page.locator("#menubar-popup-file .menubar-entry").count() == 7, "File menu works in the focus window")
            focus_page.locator("#menubar-popup-file [data-item-id='app-save-as']").click()
            focus_page.wait_for_timeout(200)
            focus_page.screenshot(path=str(SHOTS / "focus-window.png"))
            check(not errors, "no main-window errors: " + "; ".join(errors[:5]))
            check(not focus_errors, "no focus-window errors: " + "; ".join(focus_errors[:5]))
            browser.close()

    print(f"Menu bar browser checks passed: {checks}")
    return 0


def main() -> int:
    try:
        import playwright  # noqa: F401
    except Exception:
        print("SKIP: playwright not installed")
        return 0
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
