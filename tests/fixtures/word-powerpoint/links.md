# formularly:// link examples

These are the link cases used by the host checks in the Word and PowerPoint
test plan. Each address is a template: replace the `{...}` placeholders with
the percent-encoded absolute path of the matching file in this folder
(the table in `links.json` names the file for each placeholder).

To print ready-to-use links for the current checkout, run:

```bash
node tests/fixtures/word-powerpoint/make-links.mjs
node tests/fixtures/word-powerpoint/make-links.mjs --json
```

| Case | Address | Expected |
| --- | --- | --- |
| edit-panel-word | `formularly://edit?file={FILE_QUADRATIC}&mode=panel&origin=word&title=Quadratic%20formula` | Formularly opens the file with the equation loaded in the panel beside the document. |
| open-window | `formularly://open?path={FILE_GAUSSIAN}&mode=window` | Formularly opens the file in a separate window. |
| edit-request-id | `formularly://edit?file={FILE_MATRIX}&mode=panel&origin=powerpoint&id=0123456789abcdef0123456789abcdef` | The request carries the 32-hex request id; a reused id is refused with 409. |
| edit-file-address | `formularly://edit?file={FILE_URL_GAUSSIAN}&mode=panel` | A local file:// address is accepted the same way as a plain path. |
| edit-plus-and-space | `formularly://edit?file={FILE_SPACED}&mode=window&title=Space%20and%20%2B%20plus` | Percent-encoded spaces and plus signs decode literally. |
| missing-file | `formularly://edit?file={MISSING_FILE}&mode=panel` | A clear document-not-found error; Formularly stays usable. |
| relative-path | `formularly://edit?file=quadratic-formula.eqe` | Relative paths are refused with a clear message. |
| unsupported-extension | `formularly://edit?file={FILE_UNSUPPORTED}&mode=panel` | An .exe path is refused as an unsupported document type. |
| unknown-action | `formularly://bogus?file={FILE_QUADRATIC}` | An unknown action is refused with a clear message. |
| unknown-parameter | `formularly://edit?file={FILE_QUADRATIC}&colour=red` | Unknown query parameters are refused. |
| fragment | `formularly://edit?file={FILE_QUADRATIC}#fragment` | A fragment in a formularly:// address is refused. |
| missing-file-parameter | `formularly://edit?mode=panel` | An address without file or path is refused. |
| bad-mode | `formularly://edit?file={FILE_QUADRATIC}&mode=sideways` | Only mode=panel and mode=window are accepted. |
| bad-request-id | `formularly://edit?file={FILE_QUADRATIC}&id=not-hex` | The request id must be 32 hexadecimal characters. |
| both-file-and-path | `formularly://edit?file={FILE_QUADRATIC}&path={FILE_GAUSSIAN}` | Passing both file and path is refused. |
| wrong-scheme | `https://example.invalid/edit?file={FILE_QUADRATIC}` | Only formularly:// addresses are accepted. |
| new-editor | `formularly://new` | Documented shortcut that opens an empty editor; handled by the launcher, not by the edit/open parser. |
