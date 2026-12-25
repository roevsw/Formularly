# Windows VSTO / COM add-ins (source)

These C# scaffolds have not been compiled yet. They target Windows + Office (Word/PowerPoint) and use a WebView2 task pane hosting Formularly taskpane served by the local HTTPS server (`python3 -m equation_editor serve --https --port 8443`).

Why a VSTO companion exists alongside the Office.js add-in:
- VSTO can react to **double-click**/selection inside native Word equations (`Application.WindowSelectionChange`, `Range.OMaths`) and open the editor pane automatically.
- VSTO can read/write OOXML package parts directly (`WordprocessingDocument`/`PresentationDocument`) for batch formatting, numbering and reconciliation.
- Office.js remains the cross-platform (Windows/Mac/Web) path; the VSTO add-in is Windows-only and optional.

Build on Windows with Visual Studio 2022 (.NET Framework 4.8, Office VSTO workload, WebView2 NuGet package). Adjust the server URL constants in `ThisAddIn.cs` if needed.

**Status:** source scaffold only; not compiled or tested in this Linux environment.
