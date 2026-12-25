# PowerPoint VSTO add-in (source scaffold)

PowerPoint's Office.js API cannot insert OOXML into existing shapes. A Windows VSTO/COM add-in can read/write the `.pptx` package directly or use the package editor (`python3 -m equation_editor export --format pptx ...`). This scaffold shows a WebView2 task pane pointed at the PowerPoint add-in page; production implementations should call the Python package library (or a .NET port of OOXML generation) to insert native `a14:m` OMML plus a `mc:Fallback` picture and JSON customXml metadata.

Not compiled or tested yet.
