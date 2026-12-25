"""Payload JSON Schema and drop-in integration checks."""
from __future__ import annotations

import importlib
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import _support
from equation_editor.formularly_ole import oleobject as oo

MEMBER_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = MEMBER_ROOT / "docs" / "formularly-equation.schema.json"


class SchemaTests(unittest.TestCase):
    def test_payload_matches_json_schema(self):
        try:
            import jsonschema
        except ImportError:  # pragma: no cover
            self.skipTest("jsonschema is not installed")
        import json
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        payload = oo.normalise_payload(
            _support.sample_record(), preview=_support.tiny_png(),
            render={"width_pt": 96.3, "height_pt": 34.6, "baseline_pt": 12.0,
                    "dpi": 300, "width_px": 100, "height_px": 50})
        jsonschema.validate(payload, schema)
        for bad in (
            {**payload, "format": "other"},
            {**payload, "rev": 0},
            {**payload, "kind": "block"},
            {**payload, "ast": []},
            {**payload, "render": {**payload["render"], "preview_sha256": "xyz"}},
        ):
            with self.assertRaises(jsonschema.ValidationError):
                jsonschema.validate(bad, schema)

    def test_built_payload_is_valid(self):
        blob = oo.build_equation_object(
            _support.sample_record(), preview=_support.tiny_png(),
            render={"width_pt": 12.0, "height_pt": 8.0, "baseline_pt": 2.0})
        obj = oo.parse_equation_object(blob)
        self.assertEqual(oo.validate_payload(obj.payload), [])


class DropInTests(unittest.TestCase):
    def test_modules_copy_into_another_package(self):
        """The three modules can be copied into an existing package directory."""
        source = MEMBER_ROOT / "equation_editor" / "formularly_ole"
        name = "eqbridge_dropin_check"
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / name
            package.mkdir()
            (package / "__init__.py").write_text("", encoding="utf-8")
            for module in ("cfb.py", "oleobject.py", "embed.py"):
                shutil.copyfile(source / module, package / module)
            sys.path.insert(0, tmp)
            try:
                imported = importlib.import_module(name + ".oleobject")
                embed = importlib.import_module(name + ".embed")
                blob = imported.build_equation_object(
                    _support.sample_record(), preview=_support.tiny_png(),
                    render={"width_pt": 10.0, "height_pt": 5.0, "baseline_pt": 1.0})
                obj = imported.parse_equation_object(blob)
                self.assertEqual(obj.id, _support.sample_record()["id"])
                self.assertEqual(obj.preview, _support.tiny_png())
                self.assertEqual(imported.PROGID, "Formularly.Equation")
                self.assertTrue(hasattr(embed, "add_embedded_equation"))
                self.assertTrue(hasattr(embed, "word_inline_run_xml"))
            finally:
                sys.path.remove(tmp)
                for key in [k for k in sys.modules if k.startswith(name)]:
                    del sys.modules[key]


if __name__ == "__main__":
    unittest.main()
