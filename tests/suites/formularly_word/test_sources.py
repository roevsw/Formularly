"""Tests for the generated VBA, VSTO and macOS sources."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import ROOT

from equation_editor.formularly_word import applescript, cli, payload as P, powerpoint_mac, protocol as PR, vba, vsto


def read_tree(root: Path) -> dict:
    out = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            out[path.relative_to(root).as_posix()] = path.read_bytes()
    return out


class TestVbaSources(unittest.TestCase):
    def setUp(self):
        self.bas = vba.render_bas()
        self.cls = vba.render_events_cls()
        self.ribbon = vba.render_ribbon_xml()
        self.files = {
            "Formularly.bas": self.bas.replace("\n", "\r\n"),
            "FormularlyEvents.cls": self.cls.replace("\n", "\r\n"),
            "FormularlyRibbon.xml": self.ribbon,
        }
        self.errors = vba.validate_vba_sources(self.files)

    def test_validates_clean(self):
        self.assertEqual(self.errors, [])

    def test_callbacks_and_ribbon_match_protocol(self):
        for callback in PR.VBA_CALLBACKS:
            self.assertIn(f"Public Sub {callback}(control As IRibbonControl)", self.bas)
            self.assertIn(f'onAction="{callback}"', self.ribbon)
        for endpoint in PR.ENDPOINTS.values():
            self.assertIn(endpoint, self.bas)
        for variable in PR.DOC_VARIABLES.values():
            self.assertTrue(variable in self.bas, variable)
        self.assertIn(P.TAG_PREFIX, self.bas)
        self.assertIn(P.LEGACY_TAG_PREFIX, self.bas)
        self.assertIn(P.META_NS_PREFIX, self.bas)
        self.assertIn("WindowBeforeDoubleClick", self.cls)
        self.assertIn("WithEvents App As Word.Application", self.cls)
        self.assertIn("AppleScriptTask", self.bas)

    def test_shortcut_keys_cover_shared_table(self):
        for shortcut in PR.SHORTCUTS.values():
            for key in shortcut["vba_keys"]:
                self.assertIn(key, self.bas)

    def test_insert_path_never_uses_omaths(self):
        self.assertNotIn("OMaths", self.bas)
        self.assertNotIn("OMaths", self.cls)

    def test_macos_double_click_session_and_paste_hooks(self):
        for token in (
            "formularly://equation/", "editSession", "readClipboard",
            "FormularlyDoubleClickSelection", "FormularlyEditSelectionWithSession",
            "FormularlyPasteEquationMacro", "FormularlyEquationUrl",
            "wdKeyCommand, wdKeyV",
        ):
            self.assertIn(token, self.bas, token)
        self.assertNotIn("formularly://edit?", self.bas)
        self.assertIn("FormularlyDoubleClickSelection Sel", self.cls)
        self.assertNotIn("FormularlyOpenEditorForId", self.cls)
        bad = dict(self.files)
        bad["Formularly.bas"] = bad["Formularly.bas"].replace("formularly://equation/", "formularly://edit?")
        self.assertTrue(any("formularly://edit" in e for e in vba.validate_vba_sources(bad)))

    def test_protected_view_guard_and_enable_editing_message(self):
        self.assertIn("ActiveProtectedViewWindow", self.bas)
        self.assertIn("Enable Editing", self.bas)
        self.assertIn("Protected View", self.bas)
        self.assertIn("Public Function FormularlyRequireEditing() As Boolean", self.bas)
        self.assertIn("FormularlyRequireEditing()", self.cls)
        for command in (
            "FormularlyInsertStaged", "FormularlyReplaceStaged", "FormularlyOpenSelected",
            "FormularlyConvertSelected", "FormularlyFormatDocument", "FormularlyRenumberDocument",
        ):
            start = self.bas.index(f"Public Sub {command}(")
            window = self.bas[start:start + 500]
            self.assertIn("FormularlyRequireEditing()", window, command)
        bad = dict(self.files)
        bad["Formularly.bas"] = bad["Formularly.bas"].replace("ActiveProtectedViewWindow", "ActiveWindow")
        self.assertTrue(any("Protected View" in e for e in vba.validate_vba_sources(bad)))

    def test_crlf_and_ascii(self):
        with tempfile.TemporaryDirectory() as tmp:
            written = vba.generate_vba(Path(tmp))
            bas_bytes = written["Formularly.bas"].read_bytes()
            cls_bytes = written["FormularlyEvents.cls"].read_bytes()
            self.assertIn(b"\r\n", bas_bytes)
            self.assertNotIn(b"\n", bas_bytes.replace(b"\r\n", b""))
            self.assertNotIn(b"\n", cls_bytes.replace(b"\r\n", b""))
            self.assertTrue(all(b < 128 for b in bas_bytes))
            self.assertTrue(all(b < 128 for b in cls_bytes))

    def test_validator_catches_faults(self):
        bad = dict(self.files)
        bad["Formularly.bas"] = bad["Formularly.bas"].replace("End Sub", "", 1)
        self.assertTrue(any("End Sub" in e or "unclosed" in e for e in vba.validate_vba_sources(bad)))
        bad = dict(self.files)
        bad["Formularly.bas"] = bad["Formularly.bas"].replace("FormularlyStartEvents", "FormularlyMissingThing", 1)
        self.assertTrue(any("undefined procedure" in e for e in vba.validate_vba_sources(bad)))
        bad = dict(self.files)
        bad["Formularly.bas"] = bad["Formularly.bas"].replace(
            "Public Sub FormularlyOpenEditor(control As IRibbonControl)", "Public Sub FormularlyOpenEditor()")
        self.assertTrue(any("IRibbonControl" in e for e in vba.validate_vba_sources(bad)))
        bad = dict(self.files)
        bad["FormularlyRibbon.xml"] = bad["FormularlyRibbon.xml"].replace('onAction="FormularlyRenumber"', 'onAction="Bogus"')
        self.assertTrue(any("Bogus" in e for e in vba.validate_vba_sources(bad)))
        bad = dict(self.files)
        bad["Formularly.bas"] = bad["Formularly.bas"].replace("Option Explicit", "")
        self.assertTrue(any("Option Explicit" in e for e in vba.validate_vba_sources(bad)))
        bad = dict(self.files)
        bad["Formularly.bas"] = bad["Formularly.bas"].replace("' Formularly", "\u2018 Formularly", 1)
        self.assertTrue(any("non-ASCII" in e for e in vba.validate_vba_sources(bad)))
        bad = dict(self.files)
        bad["Formularly.bas"] = bad["Formularly.bas"].replace("\r\n", "\n")
        self.assertTrue(any("CRLF" in e for e in vba.validate_vba_sources(bad)))


class TestVstoSources(unittest.TestCase):
    def setUp(self):
        self.files = {
            "ThisAddIn.cs": vsto.render_addin(),
            "ThisAddIn.Designer.cs": vsto.render_designer(),
            "FormularlyRibbon.cs": vsto.render_ribbon_class(),
            "FormularlyObjects.cs": vsto.render_objects(),
            "FormularlyClient.cs": vsto.render_client(),
            "Properties/AssemblyInfo.cs": vsto.render_assembly_info(),
            "Ribbon.xml": vsto.render_ribbon_xml(),
            "EquationEditorWordAddIn.csproj": vsto.render_csproj(),
        }

    def test_validates_clean(self):
        self.assertEqual(vsto.validate_vsto_sources(self.files), [])

    def test_ribbon_callbacks_and_protocol(self):
        for callback in PR.VSTO_CALLBACKS:
            self.assertIn(callback, self.files["Ribbon.xml"])
            self.assertIn(f"public void {callback}(Office.IRibbonControl control)", self.files["FormularlyRibbon.cs"])
        combined = "\n".join(self.files.values())
        for token in (
            PR.PROTOCOL, PR.ENDPOINTS["prepare"], PR.ENDPOINTS["resolve"],
            PR.ENDPOINTS["to_omml"], PR.ENDPOINTS["take"],
            PR.DOC_VARIABLES["service"], PR.DOC_VARIABLES["open_mode"],
            PR.DOC_VARIABLES["last_id"], P.TAG_PREFIX, P.LEGACY_TAG_PREFIX,
            P.META_NS_PREFIX, P.LEGACY_STORE_NS,
        ):
            self.assertIn(token, combined)

    def test_project_file_and_embedded_ribbon(self):
        csproj = self.files["EquationEditorWordAddIn.csproj"]
        self.assertIn("<EmbeddedResource Include=\"Ribbon.xml\" />", csproj)
        self.assertIn("Microsoft.Web.WebView2.WinForms", csproj)
        self.assertIn("VSTO.targets", csproj)
        self.assertIn("v4.8", csproj)
        for name in (
            "ThisAddIn.cs", "ThisAddIn.Designer.cs", "FormularlyRibbon.cs",
            "FormularlyObjects.cs", "FormularlyClient.cs", "Properties\\AssemblyInfo.cs",
        ):
            self.assertIn(f'Compile Include="{name}"', csproj)

    def test_no_default_omml_conversion(self):
        self.assertNotIn("OMaths.Add", "".join(self.files.values()))
        self.assertIn("ConvertSelectedToWordEquation", self.files["FormularlyObjects.cs"])

    def test_protected_view_guard_and_service_message(self):
        addin = self.files["ThisAddIn.cs"]
        self.assertIn("ActiveProtectedViewWindow", addin)
        self.assertIn("Enable Editing", addin)
        self.assertIn("Protected View", addin)
        self.assertIn("private bool RequireEditing()", addin)
        self.assertGreaterEqual(addin.count("RequireEditing()"), 6)
        self.assertIn("Start the local automation service and try again; the document was not changed.", self.files["FormularlyClient.cs"])
        bad = dict(self.files)
        bad["ThisAddIn.cs"] = bad["ThisAddIn.cs"].replace("ActiveProtectedViewWindow", "ActiveWindow")
        self.assertTrue(any("Protected View" in e for e in vsto.validate_vsto_sources(bad)))

    def test_validator_catches_faults(self):
        bad = dict(self.files)
        bad["FormularlyObjects.cs"] = bad["FormularlyObjects.cs"] + "\n}"
        self.assertTrue(any("unbalanced" in e for e in vsto.validate_vsto_sources(bad)))
        bad = dict(self.files)
        bad["FormularlyRibbon.cs"] = bad["FormularlyRibbon.cs"].replace(
            "public void OnRenumber(Office.IRibbonControl control)", "public void OnRenumber()")
        self.assertTrue(any("OnRenumber" in e for e in vsto.validate_vsto_sources(bad)))
        bad = dict(self.files)
        bad["EquationEditorWordAddIn.csproj"] = bad["EquationEditorWordAddIn.csproj"].replace(
            '<Compile Include="FormularlyClient.cs" />', "")
        self.assertTrue(any("FormularlyClient.cs" in e for e in vsto.validate_vsto_sources(bad)))
        bad = dict(self.files)
        bad["ThisAddIn.cs"] = bad["ThisAddIn.cs"].replace("WindowBeforeDoubleClick", "WindowClick")
        self.assertTrue(any("WindowBeforeDoubleClick" in e for e in vsto.validate_vsto_sources(bad)))
        bad = dict(self.files)
        bad["Ribbon.xml"] = bad["Ribbon.xml"].replace('onAction="OnRenumber"', 'onAction="Nope"')
        self.assertTrue(any("Nope" in e for e in vsto.validate_vsto_sources(bad)))


class TestAppleScript(unittest.TestCase):
    def test_validates_clean(self):
        script = applescript.render_script()
        self.assertEqual(applescript.validate_applescript_source(script), [])
        powerpoint = applescript.render_powerpoint_script()
        self.assertEqual(applescript.validate_applescript_source(powerpoint, target="powerpoint"), [])
        helper = applescript.render_clipboard_helper()
        self.assertEqual(applescript.validate_clipboard_helper(helper), [])

    def test_handlers_and_protocol(self):
        script = applescript.render_script()
        for handler in (
            "on httpPostFile(", "on temporaryFolder(", "on openURL(",
            "on editSession(", "on readClipboard(", "on writeUTF8File(",
            "on manifestValue(", "on jsonStringValue(",
            "on open location", "on open theFiles", "on run argv",
        ):
            self.assertIn(handler, script)
        for token in (
            PR.PROTOCOL, PR.ENDPOINTS["stage"], PR.OLE_SESSIONS_PATH,
            PR.HANDOFF_SESSION_PATH, "format=manifest", "Authorization: Bearer",
            "com.microsoft.Word", "FormularlyWord.applescript", "FormularlyClipboard.js",
            PR.PASTEBOARD_TYPE, "org.formularly.equation", "option down", "command down",
            "/usr/bin/osascript -l JavaScript",
        ):
            self.assertIn(token, script, token)
        for shortcut in PR.SHORTCUTS.values():
            self.assertIn(f'"{shortcut["key"]}"', script)
        powerpoint = applescript.render_powerpoint_script()
        for token in ("com.microsoft.Powerpoint", "FormularlyPowerPoint.applescript", "targetHost : \"powerpoint\""):
            self.assertIn(token, powerpoint, token)

    def test_clipboard_helper_reads_custom_type_and_pictures(self):
        helper = applescript.render_clipboard_helper()
        for token in (
            "org.formularly.equation", "public.png", "public.svg-image",
            "NSPasteboard", "generalPasteboard", PR.PROTOCOL, "payload.json",
            "not_formularly", "invalid_payload",
        ):
            self.assertIn(token, helper, token)
        node = shutil.which("node") or str(Path.home() / ".local" / "node" / "bin" / "node")
        if Path(node).is_file():
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "FormularlyClipboard.js"
                path.write_text(helper, encoding="utf-8")
                proc = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_no_removed_word_macro_commands(self):
        script = applescript.render_script()
        self.assertNotIn("do Visual Basic", script)
        self.assertNotIn("run VB macro", script)

    def test_validator_catches_faults(self):
        script = applescript.render_script()
        bad = script.replace("end tell", "", 1)
        self.assertTrue(applescript.validate_applescript_source(bad))
        bad = script.replace("on httpPostFile(paramString)", "on otherName(paramString)")
        self.assertTrue(any("httpPostFile" in e for e in applescript.validate_applescript_source(bad)))
        bad = script + '\ndo Visual Basic "x"\n'
        self.assertTrue(any("do Visual Basic" in e for e in applescript.validate_applescript_source(bad)))
        bad = script.replace("on run argv", "on run argv\nif true then")
        self.assertTrue(applescript.validate_applescript_source(bad))
        bad = script.replace("editSession", "somethingElse")
        self.assertTrue(any("editSession" in e for e in applescript.validate_applescript_source(bad)))
        helper = applescript.render_clipboard_helper()
        self.assertTrue(applescript.validate_clipboard_helper(helper.replace("org.formularly.equation", "x")))
        self.assertTrue(applescript.validate_clipboard_helper(helper + "\n{" ))


class TestPowerPointSources(unittest.TestCase):
    def setUp(self):
        self.files = {
            "FormularlyPowerPoint.bas": powerpoint_mac.render_bas().replace("\n", "\r\n"),
            "FormularlyPowerPointEvents.cls": powerpoint_mac.render_events_cls().replace("\n", "\r\n"),
            "FormularlyPowerPointRibbon.xml": powerpoint_mac.render_ribbon_xml(),
        }

    def test_validates_clean(self):
        self.assertEqual(powerpoint_mac.validate_powerpoint_vba_sources(self.files), [])

    def test_callbacks_events_and_protocol(self):
        bas = self.files["FormularlyPowerPoint.bas"]
        cls = self.files["FormularlyPowerPointEvents.cls"]
        ribbon = self.files["FormularlyPowerPointRibbon.xml"]
        for callback in powerpoint_mac.POWERPOINT_CALLBACKS:
            self.assertIn(f"Public Sub {callback}(control As IRibbonControl)", bas)
            self.assertIn(f'onAction="{callback}"', ribbon)
        for token in (
            "WindowBeforeDoubleClick", "WithEvents App As PowerPoint.Application",
            "Cancel = True", "AppleScriptTask", "FormularlyPowerPoint.applescript",
            "editSession", "readClipboard", "FEQ_ID", "FEQ_REV",
            PR.ENDPOINTS["prepare"], PR.ENDPOINTS["resolve"], PR.ENDPOINTS["take"],
            PR.ENDPOINTS["stage"], PR.PROTOCOL, "formularly://equation/",
            PR.PASTEBOARD_TYPE,
        ):
            self.assertIn(token, bas + cls, token)
        self.assertNotIn("formularly://edit?", bas)
        self.assertNotIn("OMaths", bas)

    def test_validator_catches_faults(self):
        bad = dict(self.files)
        bad["FormularlyPowerPoint.bas"] = bad["FormularlyPowerPoint.bas"].replace("End Sub", "", 1)
        self.assertTrue(any("End Sub" in e for e in powerpoint_mac.validate_powerpoint_vba_sources(bad)))
        bad = dict(self.files)
        bad["FormularlyPowerPointEvents.cls"] = bad["FormularlyPowerPointEvents.cls"].replace("WindowBeforeDoubleClick", "WindowClick")
        self.assertTrue(powerpoint_mac.validate_powerpoint_vba_sources(bad))
        bad = dict(self.files)
        bad["FormularlyPowerPointRibbon.xml"] = bad["FormularlyPowerPointRibbon.xml"].replace('onAction="FormularlyPasteEquation"', 'onAction="Bogus"')
        self.assertTrue(powerpoint_mac.validate_powerpoint_vba_sources(bad))
        bad = dict(self.files)
        bad["FormularlyPowerPoint.bas"] = bad["FormularlyPowerPoint.bas"].replace("Option Explicit", "")
        self.assertTrue(powerpoint_mac.validate_powerpoint_vba_sources(bad))
        bad = dict(self.files)
        bad["FormularlyPowerPoint.bas"] = bad["FormularlyPowerPoint.bas"].replace("Formularly", "Formularly\u2019", 1)
        self.assertTrue(powerpoint_mac.validate_powerpoint_vba_sources(bad))
        bad = dict(self.files)
        bad["FormularlyPowerPoint.bas"] = bad["FormularlyPowerPoint.bas"].replace("\r\n", "\n")
        self.assertTrue(powerpoint_mac.validate_powerpoint_vba_sources(bad))


class TestStableLinks(unittest.TestCase):
    def test_equation_url_builder_uses_stable_marker(self):
        self.assertEqual(
            PR.equation_url("eq_0123456789AB", rev=3, mode="window"),
            "formularly://equation/eq_0123456789AB?rev=3&mode=window",
        )
        self.assertEqual(
            PR.equation_url("eq_0123456789AB"),
            "formularly://equation/eq_0123456789AB?mode=panel",
        )
        with self.assertRaises(PR.ProtocolError):
            PR.equation_url("")
        from equation_editor.formularly_word import automation as A
        self.assertEqual(
            A.editor_url("eq_0123456789AB", 2, "panel"),
            "formularly://equation/eq_0123456789AB?rev=2&mode=panel",
        )


class TestEmittedTree(unittest.TestCase):
    def test_generated_tree_matches_generators(self):
        committed = ROOT / "integrations" / "word-automation" / "generated"
        self.assertTrue(committed.is_dir(), "generated/ folder is missing")
        with tempfile.TemporaryDirectory() as tmp:
            cli.emit_tree(Path(tmp))
            fresh = read_tree(Path(tmp))
        current = read_tree(committed)
        self.assertEqual(sorted(fresh), sorted(current))
        for name, data in fresh.items():
            # Text checkouts normalise CRLF/LF; VBA needs CRLF when written.
            self.assertEqual(
                current[name].replace(b"\r\n", b"\n"),
                data.replace(b"\r\n", b"\n"),
                name,
            )

    def test_emit_and_check_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            proc = subprocess.run(
                [sys.executable, "-m", "equation_editor.formularly_word", "emit", "--out", str(out)],
                cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("vba/Formularly.bas", proc.stdout)
            self.assertIn("vsto/ThisAddIn.cs", proc.stdout)
            self.assertIn("mac/FormularlyWord.applescript", proc.stdout)
            self.assertIn("mac/FormularlyPowerPoint.applescript", proc.stdout)
            self.assertIn("mac/FormularlyClipboard.js", proc.stdout)
            self.assertIn("powerpoint-mac/FormularlyPowerPoint.bas", proc.stdout)
            check = subprocess.run(
                [sys.executable, "-m", "equation_editor.formularly_word", "check", "--dir", str(out)],
                cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(check.returncode, 0, check.stderr)
            self.assertIn("sources ok", check.stdout)
            broken = out / "vba" / "Formularly.bas"
            broken.write_bytes(broken.read_bytes().replace(b"End Sub", b"", 1))
            bad = subprocess.run(
                [sys.executable, "-m", "equation_editor.formularly_word", "check", "--dir", str(out)],
                cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(bad.returncode, 1)

    def test_generated_files_nonempty_and_no_placeholders(self):
        for path in (ROOT / "integrations" / "word-automation" / "generated").rglob("*"):
            if path.is_file():
                text = path.read_bytes().decode("utf-8")
                self.assertGreater(len(text), 100, path.name)
                self.assertNotIn("__SERVICE__", text)
                self.assertNotIn("__PROTOCOL__", text)
                self.assertNotIn("__EP_", text)

    def test_service_default_consistency(self):
        self.assertIn(PR.SERVICE_DEFAULT, vba.render_bas())
        self.assertIn(PR.SERVICE_DEFAULT, vsto.render_objects())
        self.assertIn(PR.SERVICE_DEFAULT, applescript.render_script())


if __name__ == "__main__":
    unittest.main()
