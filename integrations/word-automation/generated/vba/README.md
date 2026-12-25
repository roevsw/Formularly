# Word VBA template

Files in this folder belong to a macro-enabled Word template (`.dotm`):

- `Formularly.bas` — standard module with the ribbon commands, picture insertion,
  in-place replacement, selection reading, conversion and batch actions.
- `FormularlyEvents.cls` — class module that handles the application's
  `WindowBeforeDoubleClick` event and opens Formularly for Formularly pictures.
- `FormularlyRibbon.xml` — custom UI ribbon definition for the **Formularly** tab.

## Build the template

1. Open Word and create a new blank document.
2. Save it as **Word Macro-Enabled Template (*.dotm)** named `Formularly.dotm`.
3. Press `Alt+F11` to open the VBA editor.
4. In the project explorer, right-click the project and choose **Import File…**;
   import `FormularlyEvents.cls` and `Formularly.bas` (in that order).
5. Close the VBA editor and save the template.
6. Add the ribbon: close Word, open `Formularly.dotm` in a RibbonX editor (or
   insert an Office 2010 Custom UI part), and paste the content of
   `FormularlyRibbon.xml` as `customUI/customUI.xml`.
7. Copy `Formularly.dotm` into the Word Startup folder so it loads for every
   document. On Windows this is the folder shown under
   **File > Options > Advanced > General > File Locations > Startup**. On macOS
   it is `~/Library/Group Containers/UBF8T346G9.Office/User Content.localized/Startup.localized/Word/`.

## macOS helper

Copy `FormularlyWord.applescript` from `generated/mac/` into
`~/Library/Application Scripts/com.microsoft.Word/`. VBA calls its
`httpPostFile`, `temporaryFolder` and `openURL` handlers through
`AppleScriptTask`. Grant Word Automation/Accessibility permission when macOS
asks, because the URL handler uses System Events to invoke the template
shortcut.

## Service address

The module posts to `http://127.0.0.1:8000`. To use a different address per document, add
a document variable named `Formularly.ServiceUrl` containing the base URL.
`Formularly.OpenMode` accepts `panel` (default) or `window`.

These files drive the local automation service in
`equation_editor/formularly_word` (`python -m equation_editor.formularly_word
serve --port 8000` from a checkout). The installed Formularly application uses
its own OLE object and Office.js add-in paths instead; this template is the
optional picture-carrier automation route and was not executed in real Word.
When the service is not running the template shows a plain message with the
service address and changes nothing in the document.

## Protected View

Word opens documents downloaded from the internet in Protected View and blocks
embedded-object editing. Every command checks for `ActiveProtectedViewWindow`
first and tells the user to click **Enable Editing** in the yellow bar above the
document before running the command again (or before double-clicking an
equation). The same rule applies to the equation objects of other editors; it is Word's own
protection, not a fault in the object.

## Commands and shortcuts

| Command | Shortcut |
|---|---|
| Insert Inline | Option+Command+I |
| Insert Display | Option+Command+D |
| Insert Numbered | Option+Command+N |
| Edit Selected | Option+Command+E |
| Replace Selected | Option+Command+R |

Insert commands take the equation staged through `POST /api/automation/stage`
(a JSON request with the equation payload), and **Replace Selected** swaps the
selected picture in place. The template does not need a VSTO runtime and uses
the same source in Word for Windows and Word for Mac.
