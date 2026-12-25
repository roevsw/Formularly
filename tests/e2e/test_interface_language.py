"""Browser checks for the English-only interface policy.

Loads Formularly in headless Chromium with a German browser locale and checks
that the interface stays English: the page declares lang="en", the menu bar
and workspace tabs show their English labels, no interface-language control
exists, and the Preferences dialog offers no language selector.  Playwright
and Chromium are optional; the script exits with status 0 and a SKIP line when
they are not installed.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
REPO_ROOT = HERE.parents[2]
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
from server_support import running_server, show_palettes, server_summary  # noqa: E402

EXPECTED_MENUS = ("File", "Edit", "View", "Format", "Style", "Size", "Preferences", "Help")
EXPECTED_TABS = ("Editor", "Calculator", "Chemistry", "Solve & Steps", "Graph", "Handwriting", "Library", "Periodic table", "History")
LANGUAGE_CONTROL = re.compile(r"\b(interface|menu|display|ui|application)\s+language\b", re.I)
LANGUAGE_NAME = re.compile(
    r"(interface|menu|display|ui|application)[-_ ]?lang(uage)?"
    r"|^(pref[-_])?(ui[-_])?(lang(uage)?|locale)([-_]?(select|choice|menu))?$"
    r"|^(language|lang|locale)[-_]?(select|choice)?$",
    re.I,
)


def run() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        print("Playwright is not installed — skipping interface-language browser check.")
        return 0

    checks = 0

    def check(condition: bool, label: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            raise AssertionError(label)

    with running_server(REPO_ROOT, label="interface_language") as server:
        print(server_summary(server))
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
            except Exception as exc:
                text = str(exc)
                if "Executable doesn" in text or "BrowserType.launch" in text:
                    print("SKIP: chromium not installed for Playwright:", exc)
                    return 0
                raise
            context = browser.new_context(locale="de-DE", service_workers="block", viewport={"width": 1560, "height": 1000})
            show_palettes(context)
            page = context.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
            page.goto(server.base + "/", wait_until="load", timeout=60000)
            page.wait_for_selector(".template-btn", timeout=8000)
            page.wait_for_selector(".menubar-button", timeout=8000)
            page.wait_for_timeout(500)

            # The browser locale is active (German), but the interface stays English.
            navigator_language = page.evaluate("navigator.language")
            check(str(navigator_language).lower().startswith("de"), f"browser locale is German (got {navigator_language!r})")
            check(page.evaluate("document.documentElement.lang") == "en", "the page declares lang=en")
            check(page.evaluate("document.documentElement.dir || 'ltr'") != "rtl", "the page is left-to-right")
            lang_tags = page.evaluate(
                "() => [...document.querySelectorAll('[lang]')].map(el => el.getAttribute('lang'))"
            )
            check(all(lang.lower() == "en" for lang in lang_tags), f"every lang attribute is English (got {lang_tags})")

            menus = page.evaluate("[...document.querySelectorAll('.menubar-button')].map(el => el.textContent.trim())")
            for label in EXPECTED_MENUS:
                check(label in menus, f"menu bar shows the English label {label!r} (got {menus})")
            check(not any(re.search(r"language", label, re.I) for label in menus), f"menu bar has no language menu (got {menus})")
            check(LANGUAGE_CONTROL.search(" ".join(menus)) is None, "menu bar has no interface-language entry")

            tabs = page.evaluate("[...document.querySelectorAll('.mode-tab')].map(el => el.textContent.trim())")
            for label in EXPECTED_TABS:
                check(label in tabs, f"workspace tab shows the English label {label!r} (got {tabs})")

            # The Preferences dialog is English and has no interface-language control.
            page.locator("#btn-settings").click()
            page.wait_for_selector("#modal-backdrop:not([hidden])", timeout=5000)
            page.wait_for_timeout(200)
            title = page.locator("#modal-title").inner_text()
            check(bool(re.search(r"Preferences", title, re.I)), f"Preferences dialog opened (title {title!r})")
            controls = page.evaluate(
                """() => [...document.querySelectorAll('#modal-body select, #modal-body input, #modal-body button, #modal-body option, #modal-body textarea')]
                    .map(el => ({
                        tag: el.tagName.toLowerCase(),
                        id: el.id || '',
                        name: el.getAttribute('name') || '',
                        label: el.getAttribute('aria-label') || '',
                        labels: [...(el.labels || [])].map(label => (label.textContent || '').trim()),
                        text: (el.textContent || '').trim().slice(0, 80),
                        options: el.tagName.toLowerCase() === 'select'
                            ? [...el.options].map(option => option.textContent.trim())
                            : [],
                    }))"""
            )
            language_words = ("english", "deutsch", "français", "francais", "español", "espanol", "italiano", "português", "portugues")
            fake = [
                control for control in controls
                if any(LANGUAGE_NAME.search(part) for part in (control["id"], control["name"], control["label"]))
                or any(LANGUAGE_CONTROL.search(text) for text in control["labels"])
                or LANGUAGE_CONTROL.search(control["text"] or "")
                or sum(1 for option in control["options"] if option.lower() in language_words) >= 2
            ]
            check(not fake, f"Preferences dialog has no language selector (found {fake})")
            form_controls = page.evaluate(
                """() => [...document.querySelectorAll('select, input')].map(el => ({
                    id: el.id || '',
                    name: el.getAttribute('name') || '',
                    label: el.getAttribute('aria-label') || '',
                    labels: [...(el.labels || [])].map(label => (label.textContent || '').trim()),
                }))"""
            )
            fake_forms = [
                control for control in form_controls
                if any(LANGUAGE_NAME.search(part) for part in (control["id"], control["name"], control["label"]))
                or any(LANGUAGE_CONTROL.search(text) for text in control["labels"])
            ]
            check(not fake_forms, f"the page has no interface-language form control (found {fake_forms})")
            page.keyboard.press("Escape")
            page.wait_for_timeout(150)
            check(page.locator("#modal-backdrop").is_hidden(), "Escape closes the Preferences dialog")

            # Reloading keeps the English interface.
            page.reload(wait_until="load", timeout=60000)
            page.wait_for_selector(".menubar-button", timeout=8000)
            page.wait_for_timeout(400)
            check(page.evaluate("document.documentElement.lang") == "en", "reload keeps lang=en")
            menus_after = page.evaluate("[...document.querySelectorAll('.menubar-button')].map(el => el.textContent.trim())")
            check(menus_after == menus, "reload keeps the English menu labels")
            check(not errors, f"no page errors ({errors})")
            browser.close()

    print(f"Interface language browser checks passed ({checks} checks)")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
