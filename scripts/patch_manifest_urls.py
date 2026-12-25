#!/usr/bin/env python3
"""Rewrite Office add-in manifest URLs to a new base URL.

Usage: python3 scripts/patch_manifest_urls.py https://editor.example.org
"""
from __future__ import annotations
import re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
def main():
    if len(sys.argv) != 2:
        print(__doc__); return 2
    base = sys.argv[1].rstrip('/')
    if not base.startswith('https://'):
        print('Office add-in manifests require an https:// base URL', file=sys.stderr); return 2
    for rel in ['office/word-addin/manifest.xml', 'office/powerpoint-addin/manifest.xml']:
        p = ROOT / rel
        s = p.read_text(encoding='utf-8')
        s = re.sub(r'https://localhost:8443', base, s)
        s = re.sub(r'<AppDomain>https://127\.0\.0\.1:8443</AppDomain>', f'<AppDomain>{base}</AppDomain>', s)
        p.write_text(s, encoding='utf-8')
        print('patched', rel)
    return 0
if __name__ == '__main__':
    raise SystemExit(main())
