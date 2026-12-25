"""macOS Info.plist, Swift and AppleScript registration artifacts."""
from __future__ import annotations

import os
import plistlib
import stat
import unittest

from _support import make_workdir

from equation_editor.eqopen import macos as mac


class TestMacOS(unittest.TestCase):
    def test_info_plist_declares_url_scheme_uti_and_document_type(self):
        data = plistlib.loads(mac.render_info_plist().encode("utf-8"))
        self.assertEqual(data["CFBundleIdentifier"], "com.formularly.app")
        self.assertEqual(data["NSPrincipalClass"], "NSApplication")
        self.assertTrue(data["LSMultipleInstancesProhibited"])
        self.assertTrue(data["NSHighResolutionCapable"])
        self.assertEqual(data["LSMinimumSystemVersion"], "11.0")

        url_types = data["CFBundleURLTypes"]
        self.assertEqual(len(url_types), 1)
        self.assertEqual(url_types[0]["CFBundleURLSchemes"], ["formularly"])
        self.assertEqual(url_types[0]["CFBundleTypeRole"], "Viewer")

        doc_types = data["CFBundleDocumentTypes"]
        self.assertEqual(doc_types[0]["LSItemContentTypes"], [mac.UTI])
        self.assertEqual(doc_types[0]["CFBundleTypeRole"], "Editor")
        self.assertEqual(doc_types[0]["LSHandlerRank"], "Owner")

        utis = data["UTExportedTypeDeclarations"]
        self.assertEqual(utis[0]["UTTypeIdentifier"], "com.formularly.equation")
        self.assertIn("public.data", utis[0]["UTTypeConformsTo"])
        self.assertIn("public.json", utis[0]["UTTypeConformsTo"])
        tags = utis[0]["UTTypeTagSpecification"]
        self.assertEqual(tags["public.filename-extension"], ["eqe", "fqeq"])
        self.assertEqual(tags["public.mime-type"], ["application/vnd.formularly.equation+json"])

    def test_info_plist_declares_pasteboard_uti(self):
        data = plistlib.loads(mac.render_info_plist().encode("utf-8"))
        identifiers = [item["UTTypeIdentifier"] for item in data["UTExportedTypeDeclarations"]]
        self.assertEqual(identifiers, ["com.formularly.equation", "org.formularly.equation"])
        pasteboard = data["UTExportedTypeDeclarations"][1]
        self.assertIn("public.data", pasteboard["UTTypeConformsTo"])
        self.assertIn("public.json", pasteboard["UTTypeConformsTo"])
        self.assertEqual(pasteboard["UTTypeTagSpecification"], {})

    def test_office_install_plan_uses_per_host_script_folders(self):
        plan = mac.office_install_plan("/Users/ada")
        self.assertEqual(plan["word_scripts"], "/Users/ada/Library/Application Scripts/com.microsoft.Word")
        self.assertEqual(plan["powerpoint_scripts"], "/Users/ada/Library/Application Scripts/com.microsoft.Powerpoint")
        self.assertIn("UBF8T346G9.Office", plan["word_startup"])
        self.assertTrue(plan["word_startup"].endswith("Startup.localized/Word"))
        self.assertIn("UBF8T346G9.Office", plan["powerpoint_addins"])
        self.assertTrue(plan["powerpoint_addins"].endswith("Add-Ins.localized"))
        self.assertEqual(plan["support"], "/Users/ada/Library/Application Support/Formularly/Office")
        self.assertEqual(mac.OFFICE_FILES["word"], ("FormularlyWord.applescript", "FormularlyClipboard.js"))
        self.assertEqual(mac.OFFICE_FILES["powerpoint"], ("FormularlyPowerPoint.applescript", "FormularlyClipboard.js"))

    def test_merge_into_existing_plist_preserves_other_entries_and_is_idempotent(self):
        existing = {
            "CFBundleName": "Existing",
            "CFBundleIdentifier": "com.example.existing",
            "CFBundleURLTypes": [{"CFBundleURLName": "other", "CFBundleURLSchemes": ["other"], "CFBundleTypeRole": "Viewer"}],
            "CFBundleDocumentTypes": [{"CFBundleTypeName": "Other", "LSItemContentTypes": ["public.plain-text"]}],
            "UTExportedTypeDeclarations": [{"UTTypeIdentifier": "com.example.other"}],
        }
        merged = mac.merge_info_plist(existing)
        self.assertEqual(merged["CFBundleName"], "Existing")
        self.assertEqual(merged["CFBundleIdentifier"], "com.example.existing")
        schemes = [item["CFBundleURLSchemes"] for item in merged["CFBundleURLTypes"]]
        self.assertIn(["other"], schemes)
        self.assertIn(["formularly"], schemes)
        doc_utis = [item["LSItemContentTypes"] for item in merged["CFBundleDocumentTypes"]]
        self.assertIn(["public.plain-text"], doc_utis)
        self.assertIn([mac.UTI], doc_utis)
        uti_ids = [item["UTTypeIdentifier"] for item in merged["UTExportedTypeDeclarations"]]
        self.assertIn("com.example.other", uti_ids)
        self.assertIn(mac.UTI, uti_ids)
        again = mac.merge_info_plist(merged)
        self.assertEqual(len(again["CFBundleURLTypes"]), len(merged["CFBundleURLTypes"]))
        self.assertEqual(len(again["CFBundleDocumentTypes"]), len(merged["CFBundleDocumentTypes"]))
        self.assertEqual(len(again["UTExportedTypeDeclarations"]), len(merged["UTExportedTypeDeclarations"]))
        # The caller's dictionary was not mutated.
        self.assertEqual(len(existing["CFBundleURLTypes"]), 1)

    def test_swift_handler_receives_url_events_and_forwards_to_dispatcher(self):
        source = mac.OPEN_URL_SWIFT
        for needle in ("kInternetEventClass", "kAEGetURL", "handleGetURL", "open urls: [URL]",
                       "formularly", "formularly-open", "open-file", "Process()", "absoluteString.count <= 4096"):
            self.assertIn(needle, source, needle)
        self.assertEqual(source.count("{"), source.count("}"))
        self.assertEqual(source.count("("), source.count(")"))

    def test_applescript_and_register_script(self):
        script = mac.APPLESCRIPT_HANDLER
        self.assertIn("on open location theURL", script)
        self.assertIn('starts with "formularly:"', script)
        self.assertIn("quoted form of theURL", script)
        self.assertIn("on open theFiles", script)
        shell = mac.REGISTER_SH
        self.assertTrue(shell.startswith("#!/bin/sh\n"))
        self.assertIn("set -eu", shell)
        self.assertIn("lsregister", shell)
        self.assertIn("/usr/bin/plutil -lint", shell)
        self.assertIn("formularly://", shell)

    def test_write_artifacts(self):
        workdir = make_workdir(self)
        files = mac.write_macos_artifacts(workdir)
        names = sorted(path.name for path in files)
        self.assertEqual(names, ["FormularlyURLHandler.applescript", "Info.plist", "OpenURLHandler.swift", "register-macos.sh"])
        parsed = plistlib.loads((workdir / "Info.plist").read_bytes())
        self.assertEqual(parsed["CFBundleURLTypes"][0]["CFBundleURLSchemes"], ["formularly"])
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE((workdir / "register-macos.sh").stat().st_mode), 0o755)


if __name__ == "__main__":
    unittest.main()
