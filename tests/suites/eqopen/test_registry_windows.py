"""Windows .reg and PowerShell registration artifacts."""
from __future__ import annotations

import unittest
import uuid
from pathlib import Path

from _support import make_workdir

from equation_editor.eqopen import registry as reg

EXE = r"C:\Program Files\Formularly\Formularly.exe"


class TestWindowsRegistry(unittest.TestCase):
    def test_clsid_is_stable_and_deterministic(self):
        expected = "{" + str(uuid.uuid5(uuid.NAMESPACE_URL, "https://formularly.app/clsid/Formularly.Equation")).upper() + "}"
        self.assertEqual(reg.CLSID, expected)
        self.assertRegex(reg.CLSID, r"^\{[0-9A-F]{8}-[0-9A-F]{4}-5[0-9A-F]{3}-[89AB][0-9A-F]{3}-[0-9A-F]{12}\}$")

    def test_install_entries_cover_ole_progid_verbs_and_protocol(self):
        entries = reg.entries_by_key(reg.install_entries(EXE))
        classes = reg.CLASSES_ROOT
        icon = f'"{EXE}",0'
        progid = f"{classes}\\{reg.PROG_ID}"
        self.assertEqual(entries[progid], {"": "Formularly Equation"})
        self.assertEqual(entries[f"{progid}\\CLSID"], {"": reg.CLSID})
        self.assertEqual(entries[f"{progid}\\Insertable"], {"": ""})
        self.assertEqual(entries[f"{progid}\\DefaultIcon"], {"": icon})
        self.assertEqual(entries[f"{progid}\\Protocol\\StdFileEditing\\Server"], {"": f'"{EXE}"'})
        self.assertIn("Formularly JSON", entries[f"{progid}\\Protocol\\StdFileEditing\\RequestDataFormats"][""])
        self.assertIn("CF_METAFILEPICT", entries[f"{progid}\\Protocol\\StdFileEditing\\RequestDataFormats"][""])
        self.assertEqual(entries[f"{progid}\\Protocol\\StdFileEditing\\SetDataFormats"][""], "Formularly JSON,Native")
        self.assertEqual(entries[f"{progid}\\Protocol\\StdFileEditing\\Verb\\0"][""], "Edit")
        self.assertEqual(entries[f"{progid}\\shell\\open\\command"][""], f'"{EXE}" --open-object "%1"')

        versioned = f"{classes}\\{reg.VERSIONED_PROG_ID}"
        self.assertEqual(entries[versioned], {"": "Formularly Equation"})
        self.assertEqual(entries[f"{versioned}\\CLSID"], {"": reg.CLSID})

        clsid = f"{classes}\\CLSID\\{reg.CLSID}"
        self.assertEqual(entries[clsid], {"": "Formularly Equation"})
        self.assertEqual(entries[f"{clsid}\\ProgID"], {"": reg.PROG_ID})
        self.assertEqual(entries[f"{clsid}\\VersionIndependentProgID"], {"": reg.PROG_ID})
        self.assertEqual(entries[f"{clsid}\\LocalServer32"], {"": f'"{EXE}"'})
        self.assertEqual(entries[f"{clsid}\\InProcHandler32"], {"": "ole32.dll"})
        self.assertEqual(entries[f"{clsid}\\MiscStatus"], {"": "0"})
        self.assertEqual(entries[f"{clsid}\\DefaultIcon"], {"": icon})
        self.assertEqual(entries[f"{clsid}\\Verb\\0"][""], "&Open,0,2")
        self.assertEqual(entries[f"{clsid}\\Verb\\1"][""], "&Edit,0,2")
        self.assertEqual(entries[f"{clsid}\\AuxUserType\\2"][""], "Equation")
        self.assertEqual(entries[f"{clsid}\\AuxUserType\\3"][""], f"Formularly {reg.APP_VERSION} Equation")
        formats = ("Formularly JSON", "PNG", "SVG", "CF_METAFILEPICT", "MathML", "TeX Input Language")
        for index, fmt in enumerate(formats):
            self.assertEqual(entries[f"{clsid}\\DataFormats\\GetSet\\{index}"], {"": fmt})

        protocol = f"{classes}\\{reg.URL_SCHEME}"
        self.assertEqual(entries[protocol][""], "URL:Formularly Equation Protocol")
        self.assertEqual(entries[protocol]["URL Protocol"], "")
        self.assertEqual(entries[f"{protocol}\\DefaultIcon"], {"": icon})
        self.assertEqual(entries[f"{protocol}\\shell\\open\\command"][""], f'"{EXE}" --open-url "%1"')

        self.assertEqual(entries[f"{classes}\\{reg.FILE_EXTENSION}"], {"": reg.FILE_PROG_ID})
        file_progid = f"{classes}\\{reg.FILE_PROG_ID}"
        self.assertEqual(entries[file_progid], {"": "Formularly Equation", "FriendlyTypeName": "Formularly Equation"})
        self.assertEqual(entries[f"{file_progid}\\DefaultIcon"], {"": icon})
        self.assertEqual(entries[f"{file_progid}\\shell\\open\\command"][""], f'"{EXE}" "%1"')
        caps = entries[reg.CAPABILITIES_KEY]
        self.assertEqual(caps["ApplicationName"], "Formularly")
        self.assertEqual(entries[f"{reg.CAPABILITIES_KEY}\\FileAssociations"], {".eqe": reg.FILE_PROG_ID})
        self.assertEqual(entries[f"{reg.CAPABILITIES_KEY}\\UrlAssociations"], {"formularly": reg.URL_SCHEME})
        self.assertEqual(entries[reg.REGISTERED_APPS_KEY]["Formularly"], r"Software\Formularly\Capabilities")

        # OLE and Explorer read these from the default value of the subkey:
        # none of them may be a named value and no value name may carry a
        # backslash-separated path.
        default_only = [
            progid, f"{progid}\\CLSID", f"{progid}\\Insertable", f"{progid}\\DefaultIcon",
            f"{progid}\\Protocol\\StdFileEditing\\Server",
            f"{progid}\\Protocol\\StdFileEditing\\RequestDataFormats",
            f"{progid}\\Protocol\\StdFileEditing\\SetDataFormats",
            f"{progid}\\Protocol\\StdFileEditing\\Verb\\0",
            f"{progid}\\shell\\open\\command",
            versioned, f"{versioned}\\CLSID",
            clsid, f"{clsid}\\ProgID", f"{clsid}\\VersionIndependentProgID",
            f"{clsid}\\LocalServer32", f"{clsid}\\InProcHandler32", f"{clsid}\\MiscStatus",
            f"{clsid}\\DefaultIcon", f"{clsid}\\Verb\\0", f"{clsid}\\Verb\\1",
            f"{clsid}\\AuxUserType\\2", f"{clsid}\\AuxUserType\\3",
            f"{protocol}\\DefaultIcon", f"{protocol}\\shell\\open\\command",
            f"{file_progid}\\DefaultIcon", f"{file_progid}\\shell\\open\\command",
        ]
        for key in default_only:
            self.assertEqual(set(entries[key]), {""}, key)
        for key, values in entries.items():
            for name in values:
                self.assertNotIn("\\", name, f"{key}: {name}")
                self.assertTrue(name == "" or "." not in name or name.startswith(".") or key.endswith("FileAssociations"), name)
        # The class keys carry their data in subkeys, not in named values.
        self.assertNotIn("CLSID", entries[progid])
        self.assertNotIn("Insertable", entries[progid])
        for key, values in entries.items():
            if key.startswith(f"{progid}\\Protocol\\StdFileEditing"):
                self.assertEqual(set(values), {""}, key)
        self.assertNotIn("LocalServer32", entries[clsid])
        self.assertNotIn("ProgID", entries[clsid])

    def test_rendered_reg_uses_utf16le_bom_and_crlf(self):
        workdir = make_workdir(self)
        files = reg.write_windows_artifacts(workdir, EXE)
        names = sorted(path.name for path in files)
        self.assertEqual(names, ["formularly-uninstall.reg", "formularly.reg", "install-formularly.ps1"])
        raw = (workdir / "formularly.reg").read_bytes()
        self.assertTrue(raw.startswith(b"\xff\xfe"))
        text = raw[2:].decode("utf-16-le")
        self.assertTrue(text.startswith("Windows Registry Editor Version 5.00\r\n"))
        self.assertIn("[HKEY_CURRENT_USER\\Software\\Classes\\Formularly.Equation]\r\n@=\"Formularly Equation\"", text)
        self.assertIn("[HKEY_CURRENT_USER\\Software\\Classes\\Formularly.Equation\\CLSID]\r\n@=\"" + reg.CLSID + "\"", text)
        expected_server = "@=\"" + reg._escape_reg_string(f'"{EXE}"') + "\""
        self.assertIn("[HKEY_CURRENT_USER\\Software\\Classes\\CLSID\\" + reg.CLSID + "\\LocalServer32]\r\n" + expected_server, text)
        self.assertIn("[HKEY_CURRENT_USER\\Software\\Classes\\Formularly.Equation\\Protocol\\StdFileEditing\\Server]", text)
        # Every section is separated by a blank line and no lone LF remains.
        self.assertIn("\r\n\r\n[HKEY_CURRENT_USER", text)
        self.assertNotIn("\n", text.replace("\r\n", ""))

    def test_parse_round_trip_with_escaped_path(self):
        exe = r'C:\Users\Jane Doe\AppData\Local\Programs\Formularly\Formularly.exe'
        text = reg.render_install(exe)
        entries = reg.entries_by_key(reg.parse_reg(text))
        progid = f"{reg.CLASSES_ROOT}\\{reg.PROG_ID}"
        self.assertEqual(entries[f"{progid}\\Protocol\\StdFileEditing\\Server"][""], f'"{exe}"')
        self.assertEqual(entries[f"{progid}\\shell\\open\\command"][""], f'"{exe}" --open-object "%1"')
        self.assertEqual(entries[f"{progid}\\DefaultIcon"][""], f'"{exe}",0')
        self.assertEqual(entries[f"{progid}\\CLSID"][""], reg.CLSID)
        clsid = f"{reg.CLASSES_ROOT}\\CLSID\\{reg.CLSID}"
        self.assertEqual(entries[f"{clsid}\\LocalServer32"][""], f'"{exe}"')
        self.assertEqual(entries[f"{clsid}\\ProgID"][""], reg.PROG_ID)

    def test_uninstall_removes_keys_and_only_our_registered_app_value(self):
        entries = reg.parse_reg(reg.render_uninstall())
        deleted = [entry.key for entry in entries if entry.delete_key]
        self.assertIn(f"{reg.CLASSES_ROOT}\\{reg.PROG_ID}", deleted)
        self.assertIn(f"{reg.CLASSES_ROOT}\\CLSID\\{reg.CLSID}", deleted)
        self.assertIn(f"{reg.CLASSES_ROOT}\\{reg.URL_SCHEME}", deleted)
        self.assertIn(r"HKEY_CURRENT_USER\Software\Formularly", deleted)
        registered = [entry for entry in entries if entry.key == reg.REGISTERED_APPS_KEY]
        self.assertEqual(len(registered), 1)
        self.assertEqual(registered[0].values, {"Formularly": None})
        rendered = reg.render_uninstall()
        self.assertIn("[HKEY_CURRENT_USER\\Software\\RegisteredApplications]\r\n\"Formularly\"=-\r\n", rendered)

    def test_invalid_executable_rejected(self):
        for bad in ("", "   ", 'C:\\bad"quote\\app.exe', "line\nbreak.exe"):
            with self.assertRaises(reg.RegistryError):
                reg.install_entries(bad)

    def test_powershell_helper_checks_effect(self):
        workdir = make_workdir(self)
        reg.write_windows_artifacts(workdir, EXE)
        ps1 = (workdir / "install-formularly.ps1").read_text(encoding="utf-8")
        self.assertIn("reg.exe import", ps1)
        self.assertIn("HKEY_CURRENT_USER\\Software\\Classes\\Formularly.Equation", ps1)
        self.assertIn("formularly.reg", ps1)
        self.assertIn("$Uninstall", ps1)
        self.assertIn("$LASTEXITCODE", ps1)
        self.assertEqual(ps1.count("{") >= 1, True)
        self.assertEqual(ps1.count("{"), ps1.count("}"))

    def test_registry_value_with_newline_is_rejected(self):
        with self.assertRaises(reg.RegistryError):
            reg._render_value("x", "a\nb")
        self.assertEqual(reg._render_value("", "value"), '@="value"')
        self.assertEqual(reg._render_value("name", None), '"name"=-')


if __name__ == "__main__":
    unittest.main()
