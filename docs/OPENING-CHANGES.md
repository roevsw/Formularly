# Release notes: equation opening

Formularly equation objects open in Formularly from Word and PowerPoint on
Windows, macOS and Word/PowerPoint for the web, and from links on Linux:

- Own objects register as `Formularly.Equation` with a real out-of-process
  OLE server (`formularly.exe /Embedding`: class factory, `IOleObject`,
  `IDataObject`, `IPersistStorage`), OLE verbs and a `formularly://` URL
  handler on Windows, a URL scheme and `com.formularly.equation` document type
  on macOS, and xdg `.desktop` / MIME handlers on Linux.
- Double-click, hyperlink, add-in selection and file open all pass through one
  signed-token dispatcher (`formularly open <link>`) and a single running
  instance, which focuses the existing window and reuses it.
- The opening mode is a persisted user choice: `panel` beside the document or
  `window` as a separate Formularly window.
- Open tokens are HMAC-signed, expire after 15 minutes and can be consumed
  once; the local HTTP service accepts only loopback clients and local origins.
- The `formularly open` command and the local service provide the open,
  open-file, link, settings, pending and instance operations.
