#!/usr/bin/env python3
"""Contrast audit for the Formularly colour tokens (WCAG 2.1 AA).

Reads the four theme token blocks from ``app/styles/theme-contrast.css``
(light, dark, high-contrast light, high-contrast dark), resolves ``var(--…)``
references and checks every token pairing the interface relies on:

* body and secondary text against every surface and background (4.5:1),
* filled controls (``--on-primary`` on ``--primary`` and ``--primary-strong``),
* status inks on their soft surfaces and on the page surfaces,
* non-text requirements: control borders and the focus ring (3:1),
* the calculator tokens (key, display, accent, danger, ok).

It also scans every stylesheet in ``app/styles/`` for rules that pair a theme
background token with a hard-coded light text colour and reports the contrast
each theme produces for that rule.

Usage:
    python3 scripts/theme_audit.py [--root .] [--json report.json] [-v]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

THEME_BLOCKS = [
    ("light", r":root\s*\{"),
    ("dark", r'html\[data-theme="dark"\]\s*\{'),
    ("high-light", r'html\[data-contrast="high"\]\s*\{'),
    ("high-dark", r'html\[data-contrast="high"\]\[data-theme="dark"\]\s*\{'),
]

NAMED_COLOURS = {
    "white": "#ffffff", "black": "#000000", "transparent": None,
    "red": "#ff0000", "green": "#008000", "blue": "#0000ff",
}

# (foreground token, background token, minimum ratio, label)
TOKEN_PAIRS = [
    ("text", "bg", 4.5, "body text on page background"),
    ("text", "surface", 4.5, "body text on surface"),
    ("text", "surface-2", 4.5, "body text on raised surface"),
    ("text", "surface-3", 4.5, "body text on tinted surface"),
    ("text-2", "bg", 4.5, "secondary text on page background"),
    ("text-2", "surface", 4.5, "secondary text on surface"),
    ("text-2", "surface-2", 4.5, "secondary text on raised surface"),
    ("text-2", "surface-3", 4.5, "secondary text on tinted surface"),
    ("muted", "bg", 4.5, "muted text on page background"),
    ("muted", "surface", 4.5, "muted text on surface"),
    ("muted", "surface-2", 4.5, "muted text on raised surface"),
    ("muted", "surface-3", 4.5, "muted text on tinted surface"),
    ("faint", "bg", 4.5, "faint text on page background"),
    ("faint", "surface", 4.5, "faint text on surface"),
    ("faint", "surface-2", 4.5, "faint text on raised surface"),
    ("primary", "bg", 4.5, "primary ink on page background"),
    ("primary", "surface", 4.5, "primary ink on surface"),
    ("primary", "primary-soft", 4.5, "primary ink on soft primary"),
    ("primary-strong", "surface", 4.5, "primary hover ink on surface"),
    ("on-primary", "primary", 4.5, "on-primary text on primary fill"),
    ("on-primary", "primary-strong", 4.5, "on-primary text on primary hover"),
    ("accent-ink", "surface", 4.5, "accent ink on surface"),
    ("accent-ink", "accent-soft", 4.5, "accent ink on soft accent"),
    ("teal-ink", "surface", 4.5, "teal ink on surface"),
    ("teal-ink", "teal-soft", 4.5, "teal ink on soft teal"),
    ("green-ink", "surface", 4.5, "green ink on surface"),
    ("green-ink", "green-soft", 4.5, "green ink on soft green"),
    ("amber-ink", "surface", 4.5, "amber ink on surface"),
    ("amber-ink", "amber-soft", 4.5, "amber ink on soft amber"),
    ("red-ink", "surface", 4.5, "red ink on surface"),
    ("red-ink", "red-soft", 4.5, "red ink on soft red"),
    ("pink-ink", "surface", 4.5, "pink ink on surface"),
    ("pink-ink", "pink-soft", 4.5, "pink ink on soft pink"),
    ("math-color", "surface", 4.5, "equation ink on surface"),
    ("math-color", "surface-2", 4.5, "equation ink on raised surface"),
    ("calc-key-fg", "calc-key-bg", 4.5, "calculator key label"),
    ("calc-key-muted", "calc-key-bg", 4.5, "calculator key hint"),
    ("calc-display-fg", "calc-display-bg", 4.5, "calculator display"),
    ("calc-accent-fg", "calc-accent-bg", 4.5, "calculator accent key"),
    ("calc-danger-fg", "calc-danger-bg", 4.5, "calculator danger ink"),
    ("calc-ok-fg", "calc-ok-bg", 4.5, "calculator ok ink"),
    ("border-control", "surface", 3.0, "control border on surface"),
    ("border-control", "surface-2", 3.0, "control border on raised surface"),
    ("border-control", "bg", 3.0, "control border on page background"),
    ("border-strong", "surface", 3.0, "strong border on surface"),
    ("focus-color", "surface", 3.0, "focus ring on surface"),
    ("focus-color", "bg", 3.0, "focus ring on page background"),
    ("focus-color", "surface-2", 3.0, "focus ring on raised surface"),
    ("focus-color", "primary-soft", 3.0, "focus ring on soft primary"),
]


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def parse_hex(value: str):
    value = value.strip().lower()
    if value in NAMED_COLOURS:
        colour = NAMED_COLOURS[value]
        if colour is None:
            return None
        value = colour
    m = re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})", value)
    if not m:
        return None
    h = m.group(1)
    if len(h) in (3, 4):
        h = "".join(ch * 2 for ch in h)
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
    return (r, g, b, a)


def parse_rgb(value: str):
    m = re.match(r"rgba?\(([^)]+)\)", value.strip())
    if not m:
        return None
    parts = [p for p in re.split(r"[ ,/]+", m.group(1).strip()) if p]
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None
    if len(nums) < 3:
        return None
    return (nums[0], nums[1], nums[2], nums[3] if len(nums) > 3 else 1.0)


def parse_colour(value: str):
    value = value.strip().lower()
    return parse_hex(value) or parse_rgb(value)


def composite(fg, bg):
    a = fg[3]
    return (fg[0] * a + bg[0] * (1 - a), fg[1] * a + bg[1] * (1 - a), fg[2] * a + bg[2] * (1 - a), 1.0)


def luminance(colour):
    def channel(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * channel(colour[0]) + 0.7152 * channel(colour[1]) + 0.0722 * channel(colour[2])


def contrast(fg, bg):
    if fg[3] < 1.0:
        fg = composite(fg, bg)
    l1, l2 = luminance(fg), luminance(bg)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def extract_block(css: str, selector_pattern: str) -> str:
    match = re.search(selector_pattern, css)
    if not match:
        return ""
    start = css.find("{", match.start())
    if start == -1:
        return ""
    depth = 0
    for i in range(start, len(css)):
        if css[i] == "{":
            depth += 1
        elif css[i] == "}":
            depth -= 1
            if depth == 0:
                return css[start + 1:i]
    return ""


def parse_tokens(block: str, parent: dict | None = None):
    tokens = dict(parent or {})
    for name, value in re.findall(r"--([\w-]+)\s*:\s*([^;]+);", block):
        tokens[name] = value.strip()
    return tokens


def resolve(name: str, tokens: dict, depth=0):
    if depth > 8:
        return None
    value = tokens.get(name)
    if value is None:
        return None
    value = value.strip()
    m = re.fullmatch(r"var\(--([\w-]+)(?:\s*,\s*([^)]+))?\)", value)
    if m:
        resolved = resolve(m.group(1), tokens, depth + 1)
        if resolved is not None:
            return resolved
        return parse_colour(m.group(2)) if m.group(2) else None
    return parse_colour(value)


def collect_themes(css: str):
    clean = strip_comments(css)
    themes = {}
    parent = None
    for theme, pattern in THEME_BLOCKS:
        block = extract_block(clean, pattern)
        tokens = parse_tokens(block, None if theme == "light" else parent)
        if theme == "light":
            parent = tokens
        themes[theme] = tokens
    return themes


def audit_tokens(themes):
    results = []
    for theme, tokens in themes.items():
        for fg_name, bg_name, minimum, label in TOKEN_PAIRS:
            fg = resolve(fg_name, tokens)
            bg = resolve(bg_name, tokens)
            if fg is None or bg is None:
                results.append({"theme": theme, "check": "token-pair", "pair": f"{fg_name} on {bg_name}", "label": label,
                                "ratio": None, "required": minimum, "ok": False,
                                "message": "token could not be resolved"})
                continue
            ratio = contrast(fg, bg)
            results.append({
                "theme": theme, "check": "token-pair", "pair": f"{fg_name} on {bg_name}", "label": label,
                "ratio": round(ratio, 2), "required": minimum, "ok": ratio >= minimum - 0.005,
            })
    return results


def parse_declarations(body: str):
    decls = {}
    for part in body.split(";"):
        if ":" not in part:
            continue
        prop, value = part.split(":", 1)
        prop = prop.strip().lower()
        value = value.strip()
        value = re.sub(r"\s*!important\s*$", "", value)
        decls[prop] = value
    return decls


def colour_values(value: str, tokens: dict):
    """Return the list of colours a declaration resolves to (gradient stops included)."""
    value = value.strip()
    lowered = value.lower()
    if lowered in ("none", "inherit", "initial", "unset", "currentcolor", "transparent"):
        return []
    if "gradient(" in lowered:
        colours = []
        for token in re.findall(r"rgba?\([^)]*\)|#[0-9a-fA-F]{3,8}|\bwhite\b|\bblack\b", value):
            parsed = parse_colour(token)
            if parsed:
                colours.append(parsed)
        return colours
    m = re.fullmatch(r"var\(--([\w-]+)(?:\s*,\s*([^)]+))?\)", value)
    if m:
        resolved = resolve(m.group(1), tokens)
        if resolved is not None:
            return [resolved]
        return [parse_colour(m.group(2))] if m.group(2) and parse_colour(m.group(2)) else []
    parsed = parse_colour(value)
    return [parsed] if parsed else []


def scan_rules(themes, css_files, root):
    """Find rules that pair a themed background token with a literal text colour."""
    findings = []
    token_background = re.compile(r"var\(--(primary|primary-strong|accent|teal|green|amber|red|pink|surface|surface-2|surface-3|bg|bg-soft|muted)\)")
    for path in css_files:
        text = strip_comments(path.read_text(encoding="utf-8"))
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
            selector_clean = " ".join(selector.split())
            if selector_clean.startswith("@"):
                continue
            decls = parse_declarations(body)
            background = decls.get("background") or decls.get("background-color")
            colour_value = decls.get("color")
            if not background or not colour_value:
                continue
            if not token_background.search(background):
                continue
            if "var(" in colour_value and not re.fullmatch(r"var\(--[\w-]+(?:\s*,[^)]+)?\)", colour_value.strip()):
                continue
            # Skip rules that deliberately mirror the surface token (they follow the theme).
            if "var(--surface)" in colour_value or "var(--text)" in colour_value or "var(--on-primary)" in colour_value or "currentColor" in colour_value:
                continue
            if "gradient(" in background:
                continue
            large = False
            size = decls.get("font-size", "")
            weight = decls.get("font-weight", "")
            m = re.match(r"([\d.]+)px", size)
            if m:
                px = float(m.group(1))
                large = px >= 24 or (px >= 18.66 and weight in ("700", "800", "900", "bold"))
            required = 3.0 if large else 4.5
            for theme, tokens in themes.items():
                bg = colour_values(background, tokens)
                fg = colour_values(colour_value, tokens)
                if not bg or not fg:
                    continue
                ratio = min(contrast(f, b) for f in fg for b in bg)
                findings.append({
                    "theme": theme, "check": "rule-colour", "file": str(path.relative_to(root)).replace("\\", "/"),
                    "selector": selector_clean[:120], "ratio": round(ratio, 2), "required": required,
                    "ok": ratio >= required - 0.005,
                    "declaration": f"color: {colour_value} on background: {background}",
                })
    return findings


def main(argv=None):
    parser = argparse.ArgumentParser(description="Formularly theme contrast audit (WCAG 2.1 AA)")
    parser.add_argument("--root", default=None, help="project root (default: parent of scripts/)")
    parser.add_argument("--json", default=None, help="write the full report as JSON")
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args(argv)
    here = Path(__file__).resolve()
    root = Path(args.root).resolve() if args.root else here.parent.parent
    theme_css = root / "app" / "styles" / "theme-contrast.css"
    if not theme_css.exists():
        print(f"theme-contrast.css not found under {root}")
        return 2
    themes = collect_themes(theme_css.read_text(encoding="utf-8"))
    token_results = audit_tokens(themes)
    css_files = sorted((root / "app" / "styles").glob("*.css"))
    rule_results = scan_rules(themes, css_files, root)

    failures = [r for r in token_results + rule_results if not r["ok"]]
    token_checks = len(token_results)
    token_failed = sum(1 for r in token_results if not r["ok"])
    rule_checks = len(rule_results)
    rule_failed = sum(1 for r in rule_results if not r["ok"])
    print(f"Theme tokens: {len(themes)} themes, {token_checks} pairings checked, {token_checks - token_failed} passed, {token_failed} failed")
    print(f"Stylesheet rules: {len(css_files)} files, {rule_checks} themed colour pairings checked, {rule_checks - rule_failed} passed, {rule_failed} failed")
    for item in token_results:
        if not item["ok"] or args.verbose:
            status = "PASS" if item["ok"] else "FAIL"
            ratio = f"{item['ratio']}" if item["ratio"] is not None else "n/a"
            print(f"  {status} [{item['theme']}] {item['pair']} = {ratio} (need {item['required']}) — {item['label']}")
    for item in rule_results:
        if not item["ok"] or args.verbose:
            status = "PASS" if item["ok"] else "FAIL"
            print(f"  {status} [{item['theme']}] {item['file']} :: {item['selector']} = {item['ratio']} (need {item['required']}) — {item['declaration']}")
    if args.json:
        Path(args.json).write_text(json.dumps({"themes": list(themes), "tokens": token_results, "rules": rule_results}, indent=2), encoding="utf-8")
        print(f"Report written to {args.json}")
    print(f"\n{'PASS' if not failures else 'FAIL'}: {len(failures)} failing contrast check(s) "
          f"({token_failed} token pairings, {rule_failed} stylesheet rules)")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
