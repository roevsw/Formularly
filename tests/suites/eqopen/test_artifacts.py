"""Checks for the browser and add-in opening hooks in the repository."""
from __future__ import annotations

import unittest
from pathlib import Path

from _support import ROOT


class TestJavaScriptHooks(unittest.TestCase):
    def test_app_hook_exports_and_endpoints(self):
        source = (ROOT / "app" / "js" / "ui" / "open-incoming.js").read_text(encoding="utf-8")
        for name in ("export function readOpenToken", "export function stripOpenToken",
                     "export async function consumeOpenToken", "export async function reportActiveEquation",
                     "export async function requestOpenToken", "export async function openEquation",
                     "export function installOpenIncoming"):
            self.assertIn(name, source)
        for endpoint in ("/api/open/consume", "/api/open/active", "/api/open/request", "/api/open/launch"):
            self.assertIn(endpoint, source)
        self.assertIn("fq1", source)
        self.assertIn("historyLike.replaceState", source)
        self.assertIn("installOpenIncoming(", (ROOT / "app" / "js" / "app.js").read_text(encoding="utf-8"))

    def test_office_hook_exports_and_markers(self):
        source = (ROOT / "office" / "shared" / "open-link.js").read_text(encoding="utf-8")
        for name in ("buildProtocolUrl", "buildWebDeepLink", "buildEquationLink", "buildAltText",
                     "parseOpenLink", "equationIdsFromText", "findOpenTarget", "requestOpen",
                     "launchOpen", "consumeOpen", "setActiveEquation"):
            self.assertIn(name, source)
        for endpoint in ("/api/open/request", "/api/open/launch", "/api/open/consume", "/api/open/active"):
            self.assertIn(endpoint, source)
        self.assertIn("formularly:eq:", source)
        self.assertIn("Formularly equation ", source)
        self.assertIn("4096", source)


if __name__ == "__main__":
    unittest.main()
