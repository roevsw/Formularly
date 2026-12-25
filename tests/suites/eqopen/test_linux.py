"""Linux .desktop and shared-mime-info artifacts."""
from __future__ import annotations

import configparser
import os
import stat
import unittest
import xml.etree.ElementTree as ET

from _support import make_workdir

from equation_editor.eqopen import linux as lin


class TestLinuxArtifacts(unittest.TestCase):
    def parse_entry(self, text: str) -> configparser.ConfigParser:
        parser = configparser.ConfigParser(interpolation=None)
        parser.optionxform = str
        parser.read_string(text)
        return parser

    def test_url_handler_desktop_entry(self):
        text = lin.build_url_handler_desktop()
        self.assertEqual(lin.validate_desktop_entry(text), [])
        parser = self.parse_entry(text)
        entry = parser["Desktop Entry"]
        self.assertEqual(entry["Type"], "Application")
        self.assertEqual(entry["NoDisplay"], "true")
        self.assertEqual(entry["Terminal"], "false")
        self.assertTrue(entry["Exec"].endswith("--open-url %u"))
        mimes = entry["MimeType"].split(";")
        self.assertIn("x-scheme-handler/formularly", mimes)
        self.assertIn("application/vnd.formularly.equation+json", mimes)
        self.assertTrue(entry["MimeType"].endswith(";"))

    def test_app_desktop_entry(self):
        text = lin.build_app_desktop()
        self.assertEqual(lin.validate_desktop_entry(text), [])
        entry = self.parse_entry(text)["Desktop Entry"]
        self.assertEqual(entry["Name"], "Formularly")
        self.assertNotIn("NoDisplay", entry)
        self.assertIn("%U", entry["Exec"])
        self.assertIn("application/vnd.formularly.equation+json", entry["MimeType"])

    def test_exec_quoting_for_paths_with_spaces_and_percent(self):
        exe = "/opt/Formularly App/bin/formularly-open"
        text = lin.build_url_handler_desktop(exe)
        self.assertIn('Exec="/opt/Formularly App/bin/formularly-open" --open-url %u', text)
        self.assertEqual(lin.validate_desktop_entry(text), [])
        quoted = lin.quote_exec_arg('/opt/100%/app"x"$y')
        self.assertTrue(quoted.startswith('"') and quoted.endswith('"'))
        self.assertIn("%%", quoted)
        self.assertIn('\\"', quoted)
        self.assertIn("\\$", quoted)
        with self.assertRaises(ValueError):
            lin.quote_exec_arg("")

    def test_validator_reports_spec_violations(self):
        self.assertNotEqual(lin.validate_desktop_entry("[Desktop Entry]\nType=Application\nName = X\nExec=x %u\n"), [])
        self.assertNotEqual(lin.validate_desktop_entry("[Desktop Entry]\nType=Application\nName=X\n"), [])
        self.assertNotEqual(lin.validate_desktop_entry("[Desktop Entry]\nType=Application\nName=X\nExec=x\n"), [])
        self.assertNotEqual(lin.validate_desktop_entry("[Desktop Entry]\nType=Application\nName=X\nExec=x %q\n"), [])
        self.assertNotEqual(lin.validate_desktop_entry("[Desktop Entry]\nType=Application\nName=X\nExec=x %u\nMimeType=text/plain\n"), [])
        self.assertNotEqual(lin.validate_desktop_entry("[Other]\nName=X\n"), [])
        self.assertNotEqual(lin.validate_desktop_entry("[Desktop Entry]\nType=Application\nName=X\nExec=x %u\nName=Y\n"), [])

    def test_mime_xml(self):
        root = ET.fromstring(lin.build_mime_xml())
        ns = "{http://www.freedesktop.org/standards/shared-mime-info}"
        self.assertEqual(root.tag, ns + "mime-info")
        node = root.find(ns + "mime-type")
        self.assertEqual(node.get("type"), "application/vnd.formularly.equation+json")
        self.assertEqual(node.find(ns + "sub-class-of").get("type"), "application/json")
        globs = [g.get("pattern") for g in node.findall(ns + "glob")]
        self.assertEqual(globs, ["*.eqe", "*.fqeq"])
        match = node.find(ns + "magic").find(ns + "match")
        self.assertEqual(match.get("value"), "equation-editor")

    def test_install_and_uninstall_scripts(self):
        self.assertIn("xdg-mime default formularly-url-handler.desktop x-scheme-handler/formularly", lin.INSTALL_SH)
        self.assertIn("application/vnd.formularly.equation+json", lin.INSTALL_SH)
        self.assertIn("update-desktop-database", lin.INSTALL_SH)
        self.assertIn("update-mime-database", lin.INSTALL_SH)
        self.assertIn('DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"', lin.INSTALL_SH)
        self.assertTrue(lin.INSTALL_SH.startswith("#!/bin/sh\n"))
        self.assertIn("rm -f", lin.UNINSTALL_SH)

    def test_write_artifacts(self):
        workdir = make_workdir(self)
        files = lin.write_linux_artifacts(workdir)
        names = sorted(path.name for path in files)
        self.assertEqual(names, ["formularly-url-handler.desktop", "formularly.desktop",
                                 "formularly.xml", "install-linux.sh", "uninstall-linux.sh"])
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE((workdir / "install-linux.sh").stat().st_mode), 0o755)
        ET.parse(workdir / "formularly.xml")


if __name__ == "__main__":
    unittest.main()
