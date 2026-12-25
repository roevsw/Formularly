# macOS Office hooks

This folder holds the generated files for Microsoft Word and PowerPoint on
macOS (Apple Silicon and Intel):

| File | Where it is installed | Purpose |
| --- | --- | --- |
| `FormularlyWord.applescript` | `~/Library/Application Scripts/com.microsoft.Word/` | `AppleScriptTask` handlers for the Word VBA template: `httpPostFile`, `temporaryFolder`, `openURL`, `editSession`, `readClipboard` |
| `FormularlyPowerPoint.applescript` | `~/Library/Application Scripts/com.microsoft.Powerpoint/` | the same handlers for the PowerPoint VBA add-in |
| `FormularlyClipboard.js` | both Application Scripts folders | reads `org.formularly.equation` and the picture types from the macOS pasteboard |
| `vba/` | imported into `Formularly.dotm` (Word Startup folder) | `Formularly.bas`, `FormularlyEvents.cls`, `FormularlyRibbon.xml` |
| `powerpoint-mac/` | imported into a `.ppam` add-in | `FormularlyPowerPoint.bas`, `FormularlyPowerPointEvents.cls`, `FormularlyPowerPointRibbon.xml` |

## How the pieces connect

1. Start the bundled Formularly application; it serves the local API on a
   loopback port.
2. Install the AppleScript and JavaScript files in the two Application Scripts
   folders listed above. `packaging/macos/install-office.sh` copies them from
   the application bundle when it is available.
3. Import the VBA files into a Word macro-enabled template (`.dotm`) placed in
   the Word Startup folder, and into a PowerPoint add-in (`.ppam`) loaded from
   **Tools > PowerPoint Add-ins**. The VBA modules install the Formularly tab
   and shortcuts.
4. Double-clicking a Formularly equation picture cancels the host's own
   double-click action, starts an editing session on the local service, opens
   the equation in Formularly, waits for **Update** or **Cancel**, and updates
   the picture, alternative text and `customXml` part in place when the
   equation was changed.
5. Copying in Formularly writes `org.formularly.equation`, a PNG and an SVG
   picture carrying the same record (plus HTML, RTF, plain text and LaTeX) to
   the macOS pasteboard. In Word, Command+V is routed to the template's paste
   handler, which inserts an editable equation; in PowerPoint use **Paste
   Formularly Equation** on the Formularly tab (PowerPoint has no macro
   keyboard binding API), while a plain paste still yields the picture.

## Limits that come from the hosts

* Word and PowerPoint for Mac do not host third-party OLE servers. The
  double-click handler lives in the VBA template/add-in, not in an OLE server.
* `AppleScriptTask` only loads scripts from `~/Library/Application Scripts/`
  for the host's bundle identifier (`com.microsoft.Word` and
  `com.microsoft.Powerpoint`).
* PowerPoint for Mac has no `Application.OnKey`/key-binding API, so Command+V
  cannot be replaced by a macro there; the ribbon command and the add-in pane
  cover that paste path.
* The scripts and the VBA projects have been checked statically and through
  the generated-source tests; they have not been executed in Word or
  PowerPoint for Mac.
