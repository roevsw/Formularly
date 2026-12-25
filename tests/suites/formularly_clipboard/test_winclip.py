"""Windows clipboard bridge: structural checks everywhere, live checks on Windows."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from support import make_png, sample_payload

from equation_editor.formularly_clipboard import winclip


class WinClipAvailabilityTests(unittest.TestCase):
    def test_availability_matches_platform(self):
        self.assertEqual(winclip.available(), sys.platform == "win32")

    @unittest.skipIf(sys.platform == "win32", "only checks the non-Windows guard")
    def test_calls_raise_on_other_systems(self):
        with self.assertRaises(RuntimeError):
            winclip.set_clipboard({})
        with self.assertRaises(RuntimeError):
            winclip.get_clipboard()
        with self.assertRaises(RuntimeError):
            winclip.copy_payload(sample_payload())
        with self.assertRaises(RuntimeError):
            winclip.paste_payload()
        with self.assertRaises(RuntimeError):
            winclip.clear_clipboard()


@unittest.skipUnless(sys.platform == "win32", "requires the Windows clipboard")
class WinClipLiveTests(unittest.TestCase):
    def setUp(self):
        try:
            winclip.get_clipboard()
            winclip.clear_clipboard()
        except OSError as exc:  # pragma: no cover - depends on an interactive desktop
            self.skipTest("clipboard is not accessible: %s" % exc)

    def tearDown(self):
        try:
            winclip.clear_clipboard()
        except OSError:
            pass

    def test_round_trip_through_system_clipboard(self):
        payload = sample_payload(rich=True)
        written = winclip.copy_payload(payload, png=make_png())
        self.assertIn("Formularly Equation", written)
        self.assertIn("Unicode Text", written)
        self.assertIn("HTML Format", written)
        self.assertIn("Rich Text Format", written)
        parsed = winclip.paste_payload()
        self.assertEqual(parsed.payload, payload)
        self.assertEqual(parsed.source, "json")

    def test_describe_clipboard_lists_formats(self):
        winclip.copy_payload(sample_payload(), png=make_png())
        described = winclip.describe_clipboard()
        self.assertGreater(described.get("Formularly Equation", 0), 0)
        self.assertGreater(described.get("PNG", 0), 0)


if __name__ == "__main__":
    unittest.main()
