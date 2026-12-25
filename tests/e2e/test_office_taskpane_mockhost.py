#!/usr/bin/env python3
"""Drive the real Word and PowerPoint task pane pages in Chromium against a
mock Office.js host and the real local service.

The mock host records inserted documents, pictures, slides, custom XML parts,
shape tags and alt text. The service is the real native server, so the
generated .docx/.pptx/.png packages and their payload carriers are the ones the
add-in receives. Skips cleanly when Playwright is not installed.
"""
from __future__ import annotations

import base64
import io
import json
import re
import struct
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve()
REPO_ROOT = HERE.parents[2]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from server_support import running_server, server_summary  # noqa: E402

MOCK_JS = (HERE.parent / "mock_office_host.js").read_text(encoding="utf-8")


def wait_contains(page, selector: str, text: str, timeout: int = 12000) -> None:
    page.wait_for_function(
        "([sel, sub]) => { const el = document.querySelector(sel); return !!el && (el.textContent || '').includes(sub); }",
        arg=[selector, text],
        timeout=timeout,
    )


def png_itxt_payload(data: bytes) -> dict:
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    pos = 8
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if kind == b"iTXt":
            sep = body.index(0)
            keyword = body[:sep].decode("latin1")
            rest = body[sep + 1:]
            assert rest[0] == 0, "compressed iTXt is not expected"
            sep1 = rest.index(0, 2)
            sep2 = rest.index(0, sep1 + 1)
            text = rest[sep2 + 1:].decode("utf-8")
            if keyword == "formularly.equation":
                return json.loads(text)
        pos += 12 + length
    raise AssertionError("formularly.equation iTXt chunk not found")


def xml_fields(xml: str) -> dict:
    import xml.etree.ElementTree as ET
    root = ET.fromstring(xml)
    out = {"attrib": dict(root.attrib), "children": {}}
    for child in root:
        name = child.tag.rsplit("}", 1)[-1]
        out["children"][name] = (child.text or "").strip()
    return out


def meta_from_xml(xml: str) -> dict:
    parsed = xml_fields(xml)
    attrib = parsed["attrib"]
    child = parsed["children"]
    ast = None
    if child.get("ast"):
        try:
            ast = json.loads(child["ast"])
        except Exception:
            ast = None
    return {
        "id": attrib.get("id"),
        "rev": int(attrib.get("rev", "0") or 0),
        "latex": child.get("latex", ""),
        "ast": ast,
    }


def run() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        print("Playwright is not installed — skipping Office mock-host browser check.")
        return 0

    checks = 0

    def check(condition: bool, label: str) -> None:
        nonlocal checks
        checks += 1
        if not condition:
            raise AssertionError(label)

    with running_server(REPO_ROOT, label="office_mockhost") as server:
        print(server_summary(server))
        if server.mode != "native":
            print("Office task pane mock-host check skipped: the Python development server does not produce Formularly own-equation packages.")
            return 0
        base = server.base
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(color_scheme="light")
            errors: list[str] = []

            def open_pane(kind: str, config: dict):
                page = context.new_page()
                page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
                page.on("console", lambda msg: errors.append(f"console: {msg.text}") if msg.type == "error" else None)
                page.route(
                    "https://appsforoffice.microsoft.com/**",
                    lambda route: route.fulfill(status=200, content_type="application/javascript", body="/* mock host */"),
                )
                page.add_init_script(script=f"window.__officeMockConfig = {json.dumps(config)};\n" + MOCK_JS)
                page.goto(base + f"/office/{kind}-addin/taskpane.html")
                expected_badge = ("Word" if kind == "word" else "PowerPoint") + " · " + config.get("platform", "OfficeOnline")
                page.wait_for_function(
                    "(label) => (document.getElementById('host-badge')?.textContent || '').includes(label)",
                    arg=expected_badge, timeout=10000,
                )
                return page

            # --- Word for the web ------------------------------------------
            word = open_pane("word", {"host": "Word", "platform": "OfficeOnline"})
            word.fill("#latex", "\\ce{2H2 + O2 ->[ignition] 2H2O}")
            word.click("#btn-insert")
            wait_contains(word, "#msg", "Inserted Formularly's equation picture")
            state = word.evaluate("""() => ({
                files: window.__officeMockState.calls.insertedFiles.length,
                pictures: window.__officeMockState.calls.insertedPictures.map(p => ({
                    location: p.location, alt: p.altTextDescription, title: p.altTextTitle,
                    alignment: p.paragraph.alignment, base64: p.base64,
                })),
                ooxml: window.__officeMockState.calls.insertedOoxml.length,
                controls: window.__officeMockState.calls.contentControls.length,
                customXml: window.__officeMockState.customXml.map(p => ({ ns: p.namespaceUri, xml: p.xml })),
            })""")
            check(state["files"] == 0, "Word web insert does not insert an OLE docx")
            check(len(state["pictures"]) == 1, "Word web insert inserts one PNG picture")
            picture = state["pictures"][0]
            check(picture["location"] == "Replace", "picture replaces the selection")
            check(picture["alignment"] == "Centered", "display equation paragraph is centred")
            match = re.fullmatch(r"Formularly equation (eq_[0-9A-HJKMNP-TV-Z]{12}) rev (\d+)", picture["alt"])
            check(match is not None, f"picture alt text carries the equation identity: {picture['alt']!r}")
            word_id = match.group(1)
            png_bytes = base64.b64decode(picture["base64"])
            payload = png_itxt_payload(png_bytes)
            check(payload["id"] == word_id and payload["rev"] == 1, "PNG iTXt payload matches the picture identity")
            check(payload["latex"].startswith("\\ce{"), "PNG payload keeps the chemistry LaTeX")
            check("chem-equation" in json.dumps(payload["ast"]) and "rightarrow" in json.dumps(payload["ast"]), "PNG payload keeps the chemistry AST and arrow kind")
            check(len(state["customXml"]) == 1, "Word customXmlPart written for the equation")
            word_meta = meta_from_xml(state["customXml"][0]["xml"])
            check(word_meta["id"] == word_id and word_meta["rev"] == 1, "Word customXml metadata has id and revision 1")
            check(word_meta["latex"].startswith("\\ce{"), "Word customXml metadata keeps the chemistry LaTeX")
            check(state["ooxml"] == 0 and state["controls"] == 0, "no OMML and no content control")

            word.evaluate(
                """(id) => { window.__officeMockState.selectionOoxml = '<w:document><w:body><w:p><w:r><w:drawing><wp:docPr id="2" name="Picture 2" descr="Formularly equation ' + id + ' rev 1"/></w:drawing></w:r></w:p></w:body></w:document>'; }""",
                word_id,
            )
            word.click("#btn-load")
            wait_contains(word, "#status", "Loaded Formularly equation (rev 1)")
            check(word.input_value("#latex").startswith("\\ce{"), "Load equation at cursor restores the chemistry LaTeX")
            word.fill("#latex", "x^2 = 9")
            word.click("#btn-update")
            wait_contains(word, "#msg", "Updated in place (rev 2)")
            updated_state = word.evaluate("""() => ({
                pictures: window.__officeMockState.calls.insertedPictures.map(p => ({ alt: p.altTextDescription, base64: p.base64 })),
                customXml: window.__officeMockState.customXml.map(p => p.xml),
            })""")
            check(len(updated_state["pictures"]) == 2, "Update inserts a replacement picture")
            last_picture = updated_state["pictures"][-1]
            check(last_picture["alt"] == f"Formularly equation {word_id} rev 2", "updated picture alt text has the same id and revision 2")
            updated_png = png_itxt_payload(base64.b64decode(last_picture["base64"]))
            check(updated_png["id"] == word_id and updated_png["rev"] == 2, "updated PNG payload has the same id and revision 2")
            updated_meta = meta_from_xml(updated_state["customXml"][0])
            check(updated_meta["id"] == word_id and updated_meta["rev"] == 2, "updated customXml metadata keeps the id and bumps the revision")
            check(updated_meta["latex"].replace(" ", "") in ("x^2=9", "x^{2}=9"), "updated customXml metadata holds the new LaTeX")
            word.close()

            # --- Word desktop path keeps the own-equation document --------
            desktop = open_pane("word", {"host": "Word", "platform": "PC"})
            desktop.fill("#latex", "x^2 = 4")
            desktop.click("#btn-insert")
            wait_contains(desktop, "#msg", "Inserted Formularly's own equation")
            file_state = desktop.evaluate("""() => ({
                files: window.__officeMockState.calls.insertedFiles.map(f => ({ location: f.location, base64: f.base64 })),
                pictures: window.__officeMockState.calls.insertedPictures.length,
                customXml: window.__officeMockState.customXml.map(p => p.xml),
            })""")
            check(len(file_state["files"]) == 1 and file_state["pictures"] == 0, "desktop Word inserts one own-equation document")
            docx_bytes = base64.b64decode(file_state["files"][0]["base64"])
            with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
                document_xml = zf.read("word/document.xml").decode("utf-8")
                check("<w:object" in document_xml and "Formularly.Equation" in document_xml, "desktop document holds the own OLE object")
                check("<w:t>Equation</w:t>" not in document_xml, "desktop insert has no stray Equation title paragraph")
                check("Formularly equation eq_" in document_xml, "desktop picture alt text carries the equation id")
                embedded = [name for name in zf.namelist() if name.startswith("word/embeddings/")]
                check(len(embedded) == 1, "one embedded equation object")
                check(any(name.startswith("word/media/eqe_") for name in zf.namelist()), "one equation picture part")
            desktop_meta = meta_from_xml(file_state["customXml"][0])
            check(desktop_meta["id"].startswith("eq_") and desktop_meta["rev"] == 1, "desktop customXml metadata written")
            desktop.close()

            # --- PowerPoint for the web ------------------------------------
            ppt = open_pane("powerpoint", {
                "host": "PowerPoint", "platform": "OfficeOnline",
                "selectedSlideId": "256#42", "maxPptApi": "1.7",
            })
            ppt.fill("#latex", "\\ce{A <=> B}")
            ppt.click("#btn-slide")
            wait_contains(ppt, "#msg", "Inserted a new slide")
            slide_state = ppt.evaluate("""() => ({
                slides: window.__officeMockState.calls.insertedSlides.map(s => ({ base64: s.base64, options: s.options })),
                presentationXml: window.__officeMockState.presentationXml.map(p => ({ ns: p.namespaceUri, xml: p.xml })),
            })""")
            check(len(slide_state["slides"]) == 1, "PowerPoint web insert inserts one slide")
            check(slide_state["slides"][0]["options"].get("targetSlideId") == "256#42", "new equation slide is inserted after the selected slide")
            with zipfile.ZipFile(io.BytesIO(base64.b64decode(slide_state["slides"][0]["base64"]))) as zf:
                names = zf.namelist()
                slide_xml = zf.read("ppt/slides/slide1.xml").decode("utf-8")
                check("<p:graphicFrame>" in slide_xml and 'progId="Formularly.Equation"' in slide_xml, "slide holds the own equation frame")
                check("<p:tags r:id=" in slide_xml, "slide frame references the shape tags part")
                check("a14:m" not in slide_xml, "slide does not use a14:m")
                tag_parts = [name for name in names if name.startswith("ppt/tags/tag") and name.endswith(".xml")]
                check(len(tag_parts) == 1, "one shape tags part")
                tags_xml = zf.read(tag_parts[0]).decode("utf-8")
                tag_values = dict(re.findall(r'<p:tag name="([^"]+)" val="([^"]*)"/>', tags_xml))
                ppt_id = tag_values.get("FEQ_ID", "")
                check(re.fullmatch(r"eq_[0-9A-HJKMNP-TV-Z]{12}", ppt_id) is not None, "FEQ_ID tag carries a canonical id")
                check(tag_values.get("FEQ_REV") == "1", "FEQ_REV tag is 1")
                check(bool(tag_values.get("FEQ_HASH")), "FEQ_HASH tag is present")
                check(tag_values.get("FEQ_KIND") == "display", "FEQ_KIND tag is display")
                check(f"Formularly Equation {ppt_id}" in slide_xml, "shape name carries the equation id")
            check(len(slide_state["presentationXml"]) == 1, "PowerPoint presentation customXmlPart written")
            check(slide_state["presentationXml"][0]["ns"].endswith(ppt_id), "presentation metadata namespace names the equation")
            ppt_meta = meta_from_xml(slide_state["presentationXml"][0]["xml"])
            check(ppt_meta["id"] == ppt_id and ppt_meta["rev"] == 1, "presentation metadata has id and revision 1")
            check(ppt_meta["latex"] == "\\ce{A <=> B}", "presentation metadata keeps the chemistry LaTeX")
            check("chem-equation" in json.dumps(ppt_meta["ast"]), "presentation metadata keeps the chemistry AST")

            ppt.evaluate(
                """(id) => { window.__officeMockState.setSelectedShape({ id: 'shape-eq', name: 'Formularly Equation ' + id, text: '', tags: { FEQ_ID: id, FEQ_REV: '1', FEQ_KIND: 'display' } }); }""",
                ppt_id,
            )
            ppt.click("#btn-load")
            wait_contains(ppt, "#status", "from presentation customXmlPart")
            check(ppt.input_value("#latex") == "\\ce{A <=> B}", "Load metadata restores the chemistry LaTeX from the presentation store")
            ppt.fill("#latex", "x^2 = 4")
            ppt.click("#btn-meta")
            wait_contains(ppt, "#msg", "at revision 2")
            shape_state = ppt.evaluate("""() => {
                const shape = window.__officeMockState.selectedShapes[0];
                return {
                    tags: Object.fromEntries(shape._tags),
                    customXml: shape._customXml.map(p => ({ ns: p.namespaceUri, xml: p.xml })),
                    presentationXml: window.__officeMockState.presentationXml.map(p => p.xml),
                };
            }""")
            check(shape_state["tags"].get("FEQ_ID") == ppt_id, "Attach metadata keeps the equation id")
            check(shape_state["tags"].get("FEQ_REV") == "2", "Attach metadata bumps the shape tag revision")
            check(len(shape_state["customXml"]) == 1, "Attach metadata writes the shape customXmlPart")
            check(meta_from_xml(shape_state["customXml"][0]["xml"])["rev"] == 2, "shape customXml holds revision 2")
            check(len(shape_state["presentationXml"]) == 1 and meta_from_xml(shape_state["presentationXml"][0])["rev"] == 2, "presentation metadata updated to revision 2")
            ppt.close()

            # --- PowerPoint host without PowerPointApi 1.7 ------------------
            old_ppt = open_pane("powerpoint", {
                "host": "PowerPoint", "platform": "OfficeOnline",
                "selectedSlideId": "256#7", "maxPptApi": "1.6",
                "selectedShape": {
                    "id": "shape-eq", "name": "Formularly Equation eq_AAAAAAAAAAAA", "text": "",
                    "tags": {"FEQ_ID": "eq_AAAAAAAAAAAA", "FEQ_REV": "1"},
                },
            })
            old_ppt.click("#btn-load")
            wait_contains(old_ppt, "#status", "no JSON AST is stored on this shape or presentation")
            old_ppt.fill("#latex", "x = 1")
            old_ppt.click("#btn-slide")
            wait_contains(old_ppt, "#msg", "Inserted a new slide")
            wait_contains(old_ppt, "#status", "PowerPointApi 1.7 is not available on this host")
            old_state = old_ppt.evaluate("""() => ({
                slides: window.__officeMockState.calls.insertedSlides.length,
                presentationXml: window.__officeMockState.presentationXml.length,
                shapeTags: Object.fromEntries(window.__officeMockState.selectedShapes[0]._tags),
            })""")
            check(old_state["slides"] == 1, "slide insertion still works without PowerPointApi 1.7")
            check(old_state["presentationXml"] == 0, "no presentation customXml is attempted without PowerPointApi 1.7")
            old_ppt.close()

            check(not errors, "no browser errors: " + "; ".join(errors[:5]))
            browser.close()

    print(f"Office task pane mock-host browser checks passed: {checks}")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
