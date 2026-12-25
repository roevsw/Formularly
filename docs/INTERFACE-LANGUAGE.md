# Interface language

Formularly's interface is English only. The application ships one language — English — and has no interface-language menu, list or selector.

## Why there is no interface-language selector

Classic equation editors offer an interface-language list in their workspace preferences. Formularly does not copy that control, because a language setting is only honest when choosing a language changes the whole interface and every offered language is complete. Formularly has no translation catalogue: its interface text is written directly in the HTML and JavaScript sources and in the application data files.

The audit in `scripts/interface_language_audit.mjs` measures the English text that an interface language would have to cover:

- 7,567 candidate user-visible strings, about 47,550 words, in the application HTML and JavaScript: 1,531 strings in the editor interface modules, 5,356 in the shared mathematics and chemistry engine (error messages, solver steps, calculator and chemistry results, tooltips), 296 in the application shell and 81 in plugins;
- 8,342 distinct English labels, about 32,000 words, in the symbol, template and equation data files, including 3,357 symbol names and descriptions, 348 template names and 810 distinct equation titles (813 entries).

A complete second language would therefore need a reviewed catalogue of more than 15,000 strings and labels covering menus, dialogs, error messages, status text, tooltips, accessibility names, help, symbol descriptions, template names and equation titles. A partial catalogue would produce a mixed-language interface, and a selector without catalogues would be a saved setting that changes nothing. Formularly therefore keeps English as its only interface language, and Workspace Preferences has no interface-language control; a static note naming English is optional, informational, and changes nothing.

## What still follows the system language

Some output is formatted by the operating system or browser rather than by an interface catalogue, and that is intended:

- Clock times and dates in the equation history and the save status use the browser locale (`toLocaleTimeString`, `toLocaleDateString`), and counts use `toLocaleString`.
- Name lists are sorted with `localeCompare`, which follows the user's collation order.
- Voice recognition requests the browser's language (`navigator.language`, falling back to `en-US`) because speech input must recognise the language being spoken. It does not change interface text.

The page declares `<html lang="en">`. No script changes the page language at runtime, and the only `navigator.language` uses are the speech-recognition input settings.

## Adding an interface language later

A language is added only together with a complete catalogue and a real switch. The requirements are:

1. A message catalogue for every user-visible string across the shell, editor, panels, dialogs, errors, tooltips and accessibility names, plus the symbol, template and equation-library labels.
2. A control in Workspace Preferences that updates open windows at once, persists with the other preferences and returns to English on Factory Settings.
3. Localisation tests that run each offered language and fail on missing or empty entries, and that check that the English default is unchanged.
4. A note in the documentation stating which languages the interface and the help pages are available in.
