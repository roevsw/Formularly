# Formularly Word VSTO add-in

Windows add-in for Microsoft Word (Office 2016 or later, 32-bit and 64-bit) that
inserts and edits Formularly equation pictures.

## What it does

- **Insert Inline / Insert Display / Insert Numbered** take the equation staged
  through the local automation service and insert it at the cursor. Inline
  pictures carry the baseline shift in the picture run (`Font.Position`,
  matching `w:position`); display equations get their own paragraph, centred or
  with centre/right tab stops and a `SEQ Equation` field wrapped in a `meqnum_…`
  bookmark.
- **Protected View:** every ribbon command and the double-click handler check
  `Application.ActiveProtectedViewWindow` first and show a message telling the
  user to click **Enable Editing** in the yellow bar above the document, because
  Word blocks embedded-object editing while a document is in Protected View.
- **Edit Selected** opens `formularly://equation/<id>?rev=…&mode=panel|window`; the open
  mode is stored in the document variable `Formularly.OpenMode`.
- **Double-click** is handled in `Application.WindowBeforeDoubleClick`: a picture
  whose alternative text carries `[eqe:v1:<id>#r<rev>]` cancels Word's default
  double-click action and opens the equation in Formularly. Word's own equation
  editor is never invoked for these pictures.
- **Replace Selected** takes the staged equation and swaps the picture in place,
  preserving the box size and, for floating shapes, the left/top position.
- **Convert to Word Equation** is the explicit, optional action that replaces a
  Formularly picture with native OMML through the service.
- **Format All Equations** re-renders every Formularly picture in the document
  using the `Formularly.FontSize` and `Formularly.Color` document variables.
- **Renumber Equations** restarts and updates the `SEQ Equation` fields of
  display equations.
- The side panel hosts `office/word-addin/taskpane.html` in WebView2. Messages
  from the pane use `{"type":"insert-inline|insert-display|insert-numbered|update-selected|open-mode|edit", ...}`.

## Payload carriers

Every inserted equation carries its lossless payload in three places:

1. `customXml` part rooted at `<eqe:equation>` in namespace
   `urn:eqe:equation:v1:<id>` (written with the same XML layout as the web app).
2. The picture files themselves: the SVG original stores the payload in a
   `<metadata id="formularly-eqe">` element, the PNG fallback in a `formularly`
   iTXt chunk.
3. The picture alternative text, which ends with `[eqe:v1:<id>#r<rev>]` and
   keeps the spoken description readable.

Older documents using the `meq:` tag prefix or the `urn:openmath:eq:1` store are
read as well.

## Build

1. Install Visual Studio 2022 with the **Office/SharePoint development** workload
   and the **Microsoft Office Word** VSTO component, .NET Framework 4.8.
2. Create a new **Word VSTO Add-in** project named `EquationEditor.WordAddIn`,
   targeting .NET Framework 4.8 and Word 2016+.
3. Replace the generated project files with the files in this folder. Keep the
   Visual Studio generated `ThisAddIn.Designer.cs` if the template provides a
   newer one; the copy here holds the standard designer types.
4. Add the **Microsoft.Web.WebView2** NuGet package (WinForms).
5. Build (`Release | AnyCPU`). The build produces `EquationEditor.WordAddIn.dll`
   and `.vsto`; Visual Studio registers the add-in when you press F5.

## Service

The add-in calls the local service at `http://127.0.0.1:8000` (override per document with
the `Formularly.ServiceUrl` variable). This is the development automation
service; start it from the repository root with:

```
python -m equation_editor.formularly_word serve --port 8000
```

The automation endpoints live under `/api/automation/` (`prepare`,
`resolve-selection`, `to-omml`, `stage`, `take`, `health`). The installed
Formularly application uses the native own-equation OLE object and Office.js
add-in paths described in `docs/WORD-POWERPOINT.md`; these VSTO sources were
not compiled or run in real Word.

## Manual check in Word

1. Start the service, press F5 in Visual Studio, open a blank document.
2. Stage an equation through `POST /api/automation/stage`, then click
   **Formularly > Insert Inline**. Confirm the picture sits on the text baseline
   and scales with the paragraph.
3. Stage another equation and click **Insert Numbered**; confirm the centre and
   right tab stops place the equation and its number.
4. Double-click the picture: Formularly opens, and Word's equation editor does
   not appear.
5. Edit the equation, click **Replace Selected**, save, close and reopen the
   document; confirm the picture and its alternative text are unchanged.
6. Right-click the picture, choose **Edit Alt Text**, and check the spoken text
   and the `[eqe:v1:...]` anchor.
7. Use **Convert to Word Equation** on a copy; confirm native OMML appears.
