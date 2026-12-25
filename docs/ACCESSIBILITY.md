# Accessibility

Formularly targets **WCAG 2.1 AA** and keyboard-only operation. Two scripts ship
with the project to check this automatically:

| Check | Command | What it covers |
|---|---|---|
| Markup and browser audit | `python3 scripts/a11y_audit.py` | Static HTML checks over `app/`, `office/` and `integrations/`, plus a headless Chromium pass over the editor shell (all nine workspace panels), the preferences/help/export dialogs, the preview page, the Word/PowerPoint task panes and the Google Docs sidebar in light, dark, high-contrast light and high-contrast dark themes. |
| Theme contrast audit | `python3 scripts/theme_audit.py` | 49 token pairings per theme (196 across the four themes) and every stylesheet rule that pairs a themed background token with a literal text colour (232 rule pairs). |

## Implemented

- **Semantic structure:** header/nav/main/aside/footer landmarks; a skip link to the equation editor; a screen-reader `h1`; labelled controls; `role="tablist"`/`role="tab"` workspace tabs with `aria-controls` and matching `role="tabpanel"` panels (when the strip is narrower than its tabs, a **More** menu with `aria-haspopup="menu"`/`aria-expanded`, arrow/Home/End keys and Escape focus restore keeps every mode reachable, and the selected tab scrolls into view); `role="application"` equation canvas with dynamic `aria-label`; `aria-live` regions for screen-reader status and toasts; dialog semantics (`role="dialog"`, `aria-modal`, labelled title, focus trap, Escape close, focus restored to the opener).
- **Keyboard operation:** caret navigation across nested slots/cells/rows with the arrow keys and Tab/Shift+Tab. Tab walks the editable containers in document order and leaves the editor at the first or last container, so keyboard focus is not trapped; Escape also leaves the canvas. Shortcut coverage, modal focus trap, visible `:focus-visible` rings (3 px, at least 3:1 against the surrounding surface in every theme).
- **Names and state:** every button, link, input, select, switch and tab has an accessible name; visible labels are contained in the accessible name (WCAG 2.5.3), for example calculator keys read “Memory clear (MC)”; toggles expose `aria-pressed`/`aria-checked`; click targets such as history entries, formula examples and the Google Docs equation list are real buttons.
- **Screen reader descriptions:** inspector alt-text field; **Describe** calls the MCP `equation_to_natural_language` tool (local fallback); **Read aloud** uses Web Speech synthesis; SVG equations include `<title>`, `<desc>` and `aria-label`; LaTeX is also available for export.
- **Contrast & theming:** light/dark themes, **High contrast** mode (strong borders, black/white or high-contrast dark palette), system `prefers-color-scheme` and `prefers-reduced-motion` support, **Reduce motion** switch disabling animations. Filled controls use the `--on-primary` ink token in every theme.
- **Zoom & reflow:** 60%–220% equation zoom control plus browser zoom; SVG scales losslessly; the shell reflows without horizontal scrolling at a 320 px viewport.
- **Touch/pen:** handwriting canvas supports Pointer Events with touch-action none and carries fallback text.
- **Export accessibility:** MathML with ARIA/title, SVG with title/desc/role=img, natural-language description field.
- **No color-only meaning:** statuses include text/checkmarks; placeholders use dashed borders and hints; the Symbols, Library and History search fields reserve 29 px of left padding so their magnifier icon never covers the placeholder text.

The searchable shortcut/command overlay (`app/js/ui/a11y.js`) is exercised by the
preview page in `tests/fixtures/a11y-demo/` through `tests/e2e/test_a11y_ui.py`;
the application shell keeps its own shortcut dialog (`#btn-shortcuts`) and live
status regions.

## Not yet done

- No third-party WCAG audit or VPAT has been carried out. The automated checks cover contrast, accessible names, roles and states, heading and landmark structure, focus visibility and order, the dialog focus trap, reduced motion and 320 px reflow; manual screen-reader passes (NVDA/VoiceOver) and criteria such as text spacing and pause/stop/hide remain manual.
- No internal selection-range model (caret editing only), so text selection/read-aloud of a subrange is not exposed via Shift+Arrow.
- Math speech is read from generated natural language rather than a dedicated math speech rules engine (e.g. ClearSpeak).
- Focus indicator inside the SVG canvas is a caret; template slots do not yet have individual focus outlines/announcements beyond the live status text.

## Testing

```bash
python3 scripts/a11y_audit.py            # static + browser audit; exits 0 when clean
python3 scripts/theme_audit.py           # token and stylesheet contrast audit
python3 tests/e2e/test_a11y_ui.py        # calculator accessibility preview page
```

`scripts/a11y_audit.py` prints SKIP lines when Playwright is not installed (the
static checks still run) and exits non-zero when any check fails. The browser
pass reports contrast for every visible text node, accessible names and required
ARIA state for every interactive control, pointer-cursor targets without
keyboard access, duplicate ids, ARIA reference integrity, heading order,
landmarks, a keyboard focus walk over the whole document, the dialog focus
trap/Escape/restore behaviour and a 320 px reflow check.

### Manual checks

1. Keyboard-only walkthrough: Tab through the top bar, palettes, canvas and panels; insert a fraction (Ctrl+F), type numerator/denominator with Tab, solve, export.
2. Screen reader: enable NVDA/VoiceOver; confirm live status updates after edits and descriptions populate via **Describe**.
3. Toggle High contrast and Reduce motion in the inspector; verify focus rings and no animations.
