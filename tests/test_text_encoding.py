"""Text files must not carry characters damaged by a wrong encoding.

A UTF-8 dash or ellipsis read as Windows-1252 and saved again turns into
"â€”" or "â€¦"; such text then shows up in the user interface.
"""
from __future__ import annotations

import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {".git", "target", "node_modules", "build", ".work", "__pycache__"}
TEXT_SUFFIXES = {".js", ".mjs", ".css", ".html", ".json", ".md", ".rs", ".py", ".ps1", ".toml", ".xml", ".txt", ".yml"}
# Windows-1252 readings of UTF-8 punctuation and accented letters.
DAMAGED = re.compile("â€|â„|â†|â‰|âˆ|Ã[\u0080-\u00bf]|Â[\u00a0-\u00bf]")


class TextEncodingTest(unittest.TestCase):
    def test_no_damaged_characters(self) -> None:
        found = []
        for folder in ("app", "native", "docs", "equation_editor", "office", "integrations", "scripts", "packaging"):
            for root, dirs, files in os.walk(ROOT / folder):
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
                for name in files:
                    path = Path(root) / name
                    if path.suffix not in TEXT_SUFFIXES:
                        continue
                    try:
                        text = path.read_text(encoding="utf-8")
                    except (UnicodeDecodeError, OSError):
                        continue
                    for number, line in enumerate(text.splitlines(), 1):
                        if DAMAGED.search(line):
                            found.append(f"{path.relative_to(ROOT)}:{number}")
        self.assertEqual(found, [], "damaged characters: " + ", ".join(found[:20]))


if __name__ == "__main__":
    unittest.main()
