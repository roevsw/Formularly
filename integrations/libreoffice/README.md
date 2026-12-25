# LibreOffice Writer extension

This extension adds a **Formularly** menu to LibreOffice Writer. It is provided as source and as the installable `dist/formularly-libreoffice.oxt` archive.

## Install

1. Start the Formularly service (default `http://127.0.0.1:8000`), or set `EQUATION_SERVICE_URL` to its base URL.
2. In LibreOffice: **Tools → Extensions → Add…** → choose `dist/formularly-libreoffice.oxt`. Keep the file name `formularly-libreoffice.oxt`: the menu commands address the script inside that package name.
3. A **Formularly** menu appears on the Writer menu bar:
   - **Insert Equation from Clipboard** — reads LaTeX from the clipboard, fetches a PNG from `/api/export/png`, inserts it as an inline image and stores the LaTeX record in the document's user-defined properties.
   - **Replace Selected Equation from Clipboard** — replaces the selected Formularly equation with the clipboard equation, keeping its id and updating the record revision.
   - **Edit Selected Equation in Formularly** — opens the web editor with the equation's LaTeX pre-filled and copies the LaTeX to the clipboard.
   - **Copy LaTeX of Selected Equation** — copies the source LaTeX of the selected equation.

Equations are inserted as inline (as-character) images, sized from the rendered PNG. Each image has `Title` = "Equation" and `Description` = `eqe:v1:<id>`; the matching document property `eqe:<id>` holds `{id, latex, title, rev, updatedAt}` with a UTC timestamp.

## Prerequisites

- LibreOffice 7.0 or newer (the package declares `LibreOffice-minimal-version` 7.0 in the LibreOffice extension namespace).
- The Python UNO runtime that ships with LibreOffice. No separate Python installation is needed.
- The Formularly service reachable at `EQUATION_SERVICE_URL` (default `http://127.0.0.1:8000`).

## Verification

A headless smoke test (Writer document, live service, real clipboard through `.uno:Copy`, script-provider invocation of every menu command, save and reopen) passes 30/30 checks in LibreOffice 26.8.3.1 on Linux x86-64. It has not been run in desktop LibreOffice on Windows or macOS.

Run it with:

```bash
LIBREOFFICE_HOME=/path/containing/program/soffice scripts/integration_smoke/run_libreoffice_smoke.sh
```
