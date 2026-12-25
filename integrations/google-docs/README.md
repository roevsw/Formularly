# Google Docs add-on

1. Create an Apps Script project bound to a Google Doc (Extensions → Apps Script).
2. Add `appsscript.json`, `Code.gs`, and `Sidebar.html` from this folder.
3. Deploy Formularly server at a public HTTPS URL and set the script property `EQUATION_SERVICE_URL` (Project Settings → Script Properties).
4. Reload the document and choose **Formularly → Open equation editor**.

The add-on renders equations through `/api/export/png`, inserts inline images whose descriptions carry `eqe:v1:<id>`, and stores the LaTeX + metadata in Document Properties for in-place editing. Requires network access from Apps Script to your editor server.

**Verification status:** the code is provided as an integration implementation and has not yet been run against Google Docs.
