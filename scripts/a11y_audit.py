#!/usr/bin/env python3
"""Formularly accessibility audit (WCAG 2.1 AA oriented).

Runs two layers of checks:

* Static markup checks over the HTML pages in ``app/``, ``office/`` and
  ``integrations/`` (language, title, zoom, ids, labels, ARIA references,
  heading order, focusable content inside ``aria-hidden`` containers).
* Browser checks through Playwright/Chromium when it is installed: computed
  contrast for every visible text node in each theme, accessible names and
  roles for interactive controls, focus visibility, dialog focus handling,
  reflow at 320 px, and the calculator/editor panels.

The script is read-only: it serves the repository over a local HTTP server,
drives a headless browser and prints a report. It exits 0 when every check
passes, 1 when any check fails, and prints SKIP lines when Playwright is not
available.

Usage:
    python3 scripts/a11y_audit.py
    python3 scripts/a11y_audit.py --root . --json a11y-report.json --verbose
    python3 scripts/a11y_audit.py --no-browser
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import socketserver
import sys
import threading
from html.parser import HTMLParser
from pathlib import Path

# ---------------------------------------------------------------------------
# Static HTML checks
# ---------------------------------------------------------------------------

ARIA_ROLES = {
    "alert", "alertdialog", "application", "article", "banner", "blockquote",
    "button", "caption", "cell", "checkbox", "code", "columnheader",
    "combobox", "complementary", "contentinfo", "definition", "deletion",
    "dialog", "directory", "document", "emphasis", "feed", "figure", "form",
    "generic", "grid", "gridcell", "group", "heading", "img", "insertion",
    "link", "list", "listbox", "listitem", "log", "main", "marquee", "math",
    "menu", "menubar", "menuitem", "menuitemcheckbox", "menuitemradio",
    "meter", "navigation", "none", "note", "option", "paragraph",
    "presentation", "progressbar", "radio", "radiogroup", "region", "row",
    "rowgroup", "rowheader", "scrollbar", "search", "searchbox", "separator",
    "slider", "spinbutton", "status", "strong", "subscript", "superscript",
    "switch", "tab", "table", "tablist", "tabpanel", "term", "textbox",
    "time", "timer", "toolbar", "tooltip", "tree", "treegrid", "treeitem",
}
VOID_ELEMENTS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}
LABELABLE = {"input", "select", "textarea"}
NO_LABEL_TYPES = {"hidden", "submit", "button", "reset", "image"}
FOCUSABLE_SELECTOR_HINT = ("a[href]", "button", "input", "select", "textarea",
                           "[tabindex]", "[contenteditable]")


class Node:
    __slots__ = ("tag", "attrs", "parent", "children", "text", "line")

    def __init__(self, tag, attrs, parent, line):
        self.tag = tag
        self.attrs = attrs
        self.parent = parent
        self.children = []
        self.text = ""
        self.line = line

    def attr(self, name, default=""):
        return self.attrs.get(name, default)

    def has(self, name):
        return name in self.attrs

    def iter(self):
        yield self
        for child in self.children:
            yield from child.iter()

    def text_content(self):
        parts = [self.text]
        for child in self.children:
            parts.append(child.text_content())
        return "".join(parts)


class DomParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#document", {}, None, 0)
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        attrs = {k: (v if v is not None else "") for k, v in attrs}
        node = Node(tag.lower(), attrs, self.stack[-1], self.getpos()[0])
        self.stack[-1].children.append(node)
        if tag.lower() not in VOID_ELEMENTS:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        attrs = {k: (v if v is not None else "") for k, v in attrs}
        node = Node(tag.lower(), attrs, self.stack[-1], self.getpos()[0])
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag):
        tag = tag.lower()
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        self.stack[-1].text += data


def parse_html(text):
    parser = DomParser()
    parser.feed(text)
    parser.close()
    return parser.root


def _describe(node):
    ident = node.attr("id")
    cls = node.attr("class").strip().split()
    name = node.tag
    if ident:
        name += "#" + ident
    elif cls:
        name += "." + ".".join(cls[:3])
    return name


def _has_label(node, root):
    """Whether a labelable control has an associated label or accessible name."""
    if node.attr("aria-label").strip() or node.attr("aria-labelledby").strip():
        return True
    ident = node.attr("id")
    if ident:
        for other in root.iter():
            if other.tag == "label" and other.attr("for") == ident:
                return True
    parent = node.parent
    while parent is not None:
        if parent.tag == "label":
            return True
        parent = parent.parent
    return False


def _visible_text(node):
    """Text content ignoring elements marked aria-hidden."""
    if node.has("aria-hidden") and node.attr("aria-hidden") == "true":
        return ""
    if node.tag in {"script", "style", "template"}:
        return ""
    parts = [node.text]
    for child in node.children:
        parts.append(_visible_text(child))
    return " ".join(p.strip() for p in parts if p.strip())


def _is_focusable(node):
    if node.tag in {"a", "area"} and node.has("href"):
        return True
    if node.tag in {"button", "input", "select", "textarea"} and not node.has("disabled"):
        return True
    if node.has("tabindex"):
        try:
            return int(node.attr("tabindex")) >= 0
        except ValueError:
            return True
    if node.attr("contenteditable").lower() in {"", "true", "plaintext-only"} and node.has("contenteditable"):
        return True
    return False


def _accessible_name_static(node, root):
    """Subset of accessible-name computation used for static checks."""
    labelledby = node.attr("aria-labelledby").strip()
    if labelledby:
        names = []
        for ref in labelledby.split():
            target = next((n for n in root.iter() if n.attr("id") == ref), None)
            if target is not None:
                names.append(target.text_content().strip())
        if any(names):
            return " ".join(names).strip()
    label = node.attr("aria-label").strip()
    if label:
        return label
    if node.tag == "input":
        itype = node.attr("type", "text").lower()
        if itype in {"submit", "button", "reset"} and node.has("value"):
            return node.attr("value").strip()
        if itype == "image" and node.has("alt"):
            return node.attr("alt").strip()
    if node.tag == "img":
        return node.attr("alt").strip()
    text = _visible_text(node).strip()
    if text:
        return text
    title = node.attr("title").strip()
    if title:
        return title
    if node.tag in {"input", "textarea"} and node.attr("placeholder").strip():
        return node.attr("placeholder").strip()
    return ""


def static_checks(html_path: Path, root: Path):
    """Run markup checks against one HTML file.

    Returns a list of dicts: {id, file, line, message, severity}.
    """
    text = html_path.read_text(encoding="utf-8")
    document = parse_html(text)
    rel = str(html_path.relative_to(root)).replace("\\", "/")
    findings = []

    def fail(check, node_or_line, message, severity="error"):
        node = node_or_line if isinstance(node_or_line, Node) else None
        findings.append({
            "check": check,
            "file": rel,
            "line": node.line if node is not None else 0,
            "element": _describe(node) if node is not None else "",
            "message": message,
            "severity": severity,
        })

    html_el = next((n for n in document.iter() if n.tag == "html"), None)
    is_fragment = html_el is None
    if not is_fragment:
        if not html_el.attr("lang").strip():
            fail("html-lang", html_el, '<html> needs a lang attribute')
        title_el = next((n for n in document.iter() if n.tag == "title"), None)
        if title_el is None or not title_el.text_content().strip():
            fail("document-title", title_el or document, "document needs a non-empty <title>")
        for meta in (n for n in document.iter() if n.tag == "meta" and n.attr("name").lower() == "viewport"):
            content = meta.attr("content").lower().replace(" ", "")
            if "user-scalable=no" in content or "user-scalable=0" in content:
                fail("viewport-zoom", meta, "viewport must not disable pinch zoom (WCAG 1.4.4)")
            for part in content.split(","):
                if part.startswith("maximum-scale="):
                    try:
                        if float(part.split("=", 1)[1]) < 2:
                            fail("viewport-zoom", meta, "maximum-scale below 2 blocks text zoom (WCAG 1.4.4)")
                    except ValueError:
                        pass

    ids = {}
    for node in document.iter():
        ident = node.attr("id")
        if ident:
            if ident in ids:
                fail("duplicate-id", node, f'duplicate id "{ident}" (first at line {ids[ident]})')
            else:
                ids[ident] = node.line

    for node in document.iter():
        role = node.attr("role").split()[0].lower() if node.attr("role").strip() else ""
        if role and role not in ARIA_ROLES:
            fail("aria-role", node, f'unknown ARIA role "{role}"')
        for ref_attr in ("aria-labelledby", "aria-describedby", "aria-controls", "aria-owns", "aria-activedescendant", "aria-details", "aria-errormessage", "aria-flowto"):
            for ref in node.attr(ref_attr).split():
                if ref not in ids:
                    fail("aria-ref", node, f'{ref_attr}="{ref}" does not match an element id')
        if node.has("tabindex"):
            try:
                if int(node.attr("tabindex")) > 0:
                    fail("positive-tabindex", node, "positive tabindex breaks natural focus order (WCAG 2.4.3)")
            except ValueError:
                fail("tabindex-value", node, f'invalid tabindex "{node.attr("tabindex")}"')
        if node.tag == "img" and not node.has("alt") and not node.has("aria-hidden"):
            fail("img-alt", node, "img needs an alt attribute (WCAG 1.1.1)")
        for attr in ("alt", "aria-label", "title", "placeholder", "aria-placeholder"):
            pass
        if node.tag in {"iframe", "frame", "object", "embed"} and not (
            node.attr("title").strip() or node.attr("aria-label").strip()
        ):
            fail("frame-title", node, f"{node.tag} needs a title (WCAG 4.1.2)")
        if node.tag in LABELABLE:
            itype = node.attr("type", "text").lower()
            if (node.tag != "input" or itype not in NO_LABEL_TYPES) and not node.has("hidden"):
                if not _has_label(node, document):
                    fail("control-label", node, "form control has no label or accessible name (WCAG 1.3.1/4.1.2)")
        if node.tag == "button" and node.attr("type").strip().lower() == "" and False:
            pass
        interactive_role = role in {"button", "tab", "switch", "checkbox", "link", "menuitem", "option", "radio", "slider", "spinbutton", "textbox", "combobox", "searchbox"}
        if (node.tag in {"button", "a"} or interactive_role) and not (node.tag == "a" and not node.has("href")):
            name = _accessible_name_static(node, document)
            if not name:
                fail("control-name", node, "interactive control has no accessible name (WCAG 4.1.2)")
        # Required ARIA state attributes
        if role in {"switch", "checkbox", "menuitemcheckbox", "menuitemradio"} and not node.has("aria-checked"):
            fail("aria-state", node, f'role="{role}" needs aria-checked')
        if role == "tab" and not node.has("aria-selected"):
            fail("aria-state", node, 'role="tab" needs aria-selected')
        if role == "slider" and not (node.has("aria-valuenow") or node.has("aria-valuetext")):
            fail("aria-state", node, 'role="slider" needs aria-valuenow or aria-valuetext')
        if role == "heading" and not node.has("aria-level"):
            fail("aria-state", node, 'role="heading" needs aria-level')

    # aria-hidden containers must not hold focusable descendants.
    for node in document.iter():
        if node.attr("aria-hidden").lower() == "true":
            for inner in node.iter():
                if inner is node:
                    continue
                if _is_focusable(inner):
                    fail("aria-hidden-focus", inner, f'focusable element inside aria-hidden container {_describe(node)} (WCAG 4.1.2)')
                    break

    # Heading order (best practice, reported as warnings).
    levels = []
    if is_fragment:
        return findings
    for node in document.iter():
        if node.tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            text = node.text_content().strip()
            if text:
                levels.append((int(node.tag[1]), node))
    previous = 0
    for level, node in levels:
        if previous and level > previous + 1:
            fail("heading-order", node, f"heading level jumps from h{previous} to h{level}", "warning")
        previous = level

    # Skip link / bypass block is reported for the app shell.
    if rel == "app/index.html":
        has_skip = any(
            n.tag == "a" and "skip" in (n.attr("class") + " " + n.attr("href")).lower()
            for n in document.iter()
        )
        if not has_skip:
            fail("bypass-block", document, "page has no skip link to the main content (WCAG 2.4.1)", "warning")

    return findings


def collect_static(root: Path):
    pages = []
    for folder in ("app", "office", "integrations"):
        base = root / folder
        if base.exists():
            pages.extend(sorted(base.rglob("*.html")))
    findings = []
    for page in pages:
        findings.extend(static_checks(page, root))
    return pages, findings


# ---------------------------------------------------------------------------
# Browser checks
# ---------------------------------------------------------------------------

PAGE_JS = r"""
(options) => {
  const out = { failures: [], warnings: [], stats: {} };

  const parseColor = (value) => {
    if (!value) return null;
    const m = String(value).match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const parts = m[1].split(/[ ,\/]+/).filter(Boolean).map(Number);
    if (parts.length < 3 || parts.some(n => Number.isNaN(n))) return null;
    return { r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1 };
  };
  const channel = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  const luminance = (c) => 0.2126 * channel(c.r) + 0.7152 * channel(c.g) + 0.0722 * channel(c.b);
  const blend = (fg, bg) => ({
    r: fg.r * fg.a + bg.r * (1 - fg.a),
    g: fg.g * fg.a + bg.g * (1 - fg.a),
    b: fg.b * fg.a + bg.b * (1 - fg.a),
    a: 1,
  });
  const contrast = (a, b) => {
    const l1 = luminance(a), l2 = luminance(b);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  };
  const gradientStops = (image) => {
    if (!image || image === 'none') return null;
    const m = image.match(/(?:linear|radial|conic)-gradient\((.*)\)/);
    if (!m) return null;
    const stops = [];
    const re = /rgba?\([^)]+\)|#[0-9a-fA-F]{3,8}/g;
    let hit;
    while ((hit = re.exec(m[1]))) {
      if (hit[0].startsWith('#')) {
        let h = hit[0].slice(1);
        if (h.length === 3) h = h.split('').map(c => c + c).join('');
        if (h.length === 4) h = h.split('').map(c => c + c).join('');
        const n = parseInt(h.slice(0, 6), 16);
        stops.push({ r: (n >> 16) & 255, g: (n >> 8) & 255, b: n & 255, a: 1 });
      } else {
        const c = parseColor(hit[0]);
        if (c) stops.push(c);
      }
    }
    return stops.length ? stops : null;
  };
  const backgroundStack = (el) => {
    // Returns { color, gradients:[{stops}] } walking up until an opaque colour.
    const layers = [];
    let node = el;
    while (node && node.nodeType === 1) {
      const cs = getComputedStyle(node);
      const bg = parseColor(cs.backgroundColor);
      const grad = gradientStops(cs.backgroundImage);
      if (grad) layers.push({ grad });
      if (bg && bg.a > 0) layers.push({ color: bg });
      if (bg && bg.a >= 1) break;
      node = node.parentElement;
    }
    let base = { r: 255, g: 255, b: 255, a: 1 };
    for (let i = layers.length - 1; i >= 0; i--) {
      const layer = layers[i];
      if (layer.color) {
        base = blend(layer.color, base);
      } else if (layer.grad) {
        // Worst-case stop: the one furthest from the text colour is evaluated by
        // the caller; keep the list so contrast can take the minimum.
        base = { gradient: layer.grad.map(s => blend(s, base)) };
      }
    }
    if (base.gradient) return base.gradient;
    return [base];
  };
  const effectiveBackgrounds = (el) => {
    // Walk ancestors collecting solid colours; return array of possible
    // backgrounds (more than one when a gradient is present).
    let node = el;
    const chain = [];
    while (node && node.nodeType === 1) {
      const cs = getComputedStyle(node);
      const bg = parseColor(cs.backgroundColor);
      const grad = gradientStops(cs.backgroundImage);
      if (grad) chain.push({ grad });
      if (bg && bg.a > 0) chain.push({ color: bg });
      if (bg && bg.a >= 1) break;
      node = node.parentElement;
    }
    let bases = [{ r: 255, g: 255, b: 255, a: 1 }];
    for (let i = chain.length - 1; i >= 0; i--) {
      const layer = chain[i];
      if (layer.color) {
        bases = bases.map(b => blend(layer.color, b));
      } else if (layer.grad) {
        const next = [];
        for (const b of bases) for (const s of layer.grad) next.push(blend(s, b));
        bases = next;
      }
    }
    return bases;
  };
  const isVisible = (el) => {
    if (!el.getClientRects().length) return false;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.visibility === 'collapse') return false;
    if (parseFloat(cs.opacity) === 0) return false;
    let node = el;
    while (node && node.nodeType === 1) {
      if (parseFloat(getComputedStyle(node).opacity) === 0) return false;
      node = node.parentElement;
    }
    const r = el.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1) return false;
    return true;
  };
  const describe = (el) => {
    if (!el || el.nodeType !== 1) return String(el);
    let name = el.tagName.toLowerCase();
    if (el.id) name += '#' + el.id;
    else if (typeof el.className === 'string' && el.className.trim()) {
      name += '.' + el.className.trim().split(/\s+/).slice(0, 3).join('.');
    }
    return name;
  };

  // ---- contrast -----------------------------------------------------------
  {
    const seen = new Set();
    const walker = document.createTreeWalker(document.documentElement, NodeFilter.SHOW_TEXT);
    let n;
    let checked = 0;
    while ((n = walker.nextNode())) {
      const text = n.nodeValue.replace(/\s+/g, ' ').trim();
      if (!text) continue;
      const el = n.parentElement;
      if (!el || seen.has(el)) continue;
      seen.add(el);
      if (['SCRIPT', 'STYLE', 'NOSCRIPT', 'TITLE', 'OPTION'].includes(el.tagName)) continue;
      if (el.closest('.sr-only, .a11y-live, [hidden]')) continue;
      if (el.closest('[disabled], [aria-disabled="true"]')) continue;
      const cs = getComputedStyle(el);
      if (cs.display === 'none') continue;
      // Effective visibility includes ancestors.
      let hidden = false;
      let cur = el;
      while (cur && cur.nodeType === 1) {
        const ccs = getComputedStyle(cur);
        if (ccs.display === 'none' || ccs.visibility === 'hidden') { hidden = true; break; }
        cur = cur.parentElement;
      }
      if (hidden) continue;
      if (!isVisible(el)) continue;
      const fg0 = parseColor(cs.color);
      if (!fg0 || fg0.a === 0) continue;
      const bgs = effectiveBackgrounds(el);
      let worst = Infinity;
      for (const bg of bgs) worst = Math.min(worst, contrast(blend(fg0, bg), bg));
      const size = parseFloat(cs.fontSize);
      const weight = parseInt(cs.fontWeight, 10) || 400;
      const large = size >= 24 || (size >= 18.66 && weight >= 700);
      const need = large ? 3.0 : 4.5;
      checked += 1;
      if (worst < need - 0.01) {
        const r = el.getBoundingClientRect();
        out.failures.push({
          check: 'contrast', selector: describe(el), text: text.slice(0, 48),
          ratio: Math.round(worst * 100) / 100, required: need,
          color: cs.color, background: bgs.length > 1 ? 'gradient' : `rgb(${Math.round(bgs[0].r)},${Math.round(bgs[0].g)},${Math.round(bgs[0].b)})`,
          fontSize: size, fontWeight: weight,
          rect: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)],
        });
      }
    }
    out.stats.contrastTextNodes = checked;
  }

  // ---- accessible names & roles ------------------------------------------
  const nameOf = (el) => {
    const labelledby = (el.getAttribute('aria-labelledby') || '').trim();
    if (labelledby) {
      const text = labelledby.split(/\s+/).map(id => {
        const target = document.getElementById(id);
        return target ? (target.getAttribute('aria-label') || target.textContent || '').trim() : '';
      }).join(' ').trim();
      if (text) return { name: text, source: 'aria-labelledby' };
    }
    const aria = (el.getAttribute('aria-label') || '').trim();
    if (aria) return { name: aria, source: 'aria-label' };
    const tag = el.tagName.toLowerCase();
    if (tag === 'input') {
      const type = (el.getAttribute('type') || 'text').toLowerCase();
      if (['button', 'submit', 'reset'].includes(type) && el.value) return { name: el.value.trim(), source: 'value' };
      if (type === 'image' && el.alt) return { name: el.alt.trim(), source: 'alt' };
    }
    if (tag === 'img') return { name: (el.getAttribute('alt') || '').trim(), source: 'alt' };
    const labels = el.labels ? [...el.labels] : [];
    const labelText = labels.map(l => l.textContent.replace(/\s+/g, ' ').trim()).filter(Boolean).join(' ');
    if (labelText) return { name: labelText, source: 'label' };
    const clone = el.cloneNode(true);
    clone.querySelectorAll('[aria-hidden="true"], svg title, svg desc').forEach(x => x.remove());
    const ownText = (clone.textContent || '').replace(/\s+/g, ' ').trim();
    if (ownText) return { name: ownText, source: 'content' };
    const title = (el.getAttribute('title') || '').trim();
    if (title) return { name: title, source: 'title' };
    const placeholder = (el.getAttribute('placeholder') || '').trim();
    if (placeholder) return { name: placeholder, source: 'placeholder' };
    return { name: '', source: 'none' };
  };
  {
    const interactiveSelector = 'button, a[href], input, select, textarea, [role="button"], [role="tab"], [role="switch"], [role="checkbox"], [role="link"], [role="menuitem"], [role="option"], [role="radio"], [role="slider"], [role="spinbutton"], [role="textbox"], [role="combobox"], [role="searchbox"], [tabindex]:not([tabindex="-1"])';
    const all = [...document.querySelectorAll(interactiveSelector)];
    let checked = 0;
    for (const el of all) {
      if (el.closest('.sr-only')) continue;
      const tag = el.tagName.toLowerCase();
      if (tag === 'input' && (el.getAttribute('type') || '').toLowerCase() === 'hidden') continue;
      if (el.closest('[hidden]')) continue;
      const { name, source } = nameOf(el);
      checked += 1;
      const role = (el.getAttribute('role') || '').trim();
      const type = (el.getAttribute('type') || '').toLowerCase();
      const isControl = tag === 'input' || tag === 'select' || tag === 'textarea';
      if (!name) {
        out.failures.push({ check: 'control-name', selector: describe(el), message: 'interactive control has no accessible name', role: role || tag });
        continue;
      }
      if (source === 'title') {
        out.warnings.push({ check: 'title-only-name', selector: describe(el), name });
      }
      if (source === 'placeholder' && isControl) {
        out.failures.push({ check: 'control-label', selector: describe(el), name, message: 'control is labelled only by its placeholder (WCAG 3.3.2)' });
      }
      if (isControl && !(tag === 'input' && ['hidden', 'submit', 'button', 'reset'].includes(type))) {
        if (!el.labels || el.labels.length === 0) {
          if (source !== 'aria-label' && source !== 'aria-labelledby' && source !== 'title') {
            out.failures.push({ check: 'control-label', selector: describe(el), name, message: 'control has no programmatic label' });
          }
        }
      }
      // 2.5.3 Label in Name: each visible text chunk must appear in the
      // accessible name (keyboard hints and hidden decorations are ignored).
      if (!isControl && (role || tag === 'button' || tag === 'a')) {
        const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
        const chunks = [];
        let textNode;
        while ((textNode = walker.nextNode())) {
          const chunk = textNode.nodeValue.replace(/\s+/g, ' ').trim();
          if (!chunk || !/[A-Za-z]{2,}/.test(chunk)) continue;
          const parent = textNode.parentElement;
          if (parent && parent.closest('[aria-hidden="true"], svg, kbd, .a11y-key-hint, script, style')) continue;
          chunks.push(chunk);
        }
        const norm = s => s.toLowerCase().replace(/\s+/g, ' ').trim();
        const missing = chunks.filter(chunk => !norm(name).includes(norm(chunk)));
        if (missing.length) {
          out.failures.push({ check: 'label-in-name', selector: describe(el), name, visible: missing.join(' / '), message: 'visible label is not part of the accessible name (WCAG 2.5.3)' });
        }
      }
      // ARIA state for toggle controls.
      if (role === 'switch' || role === 'checkbox') {
        if (!el.hasAttribute('aria-checked')) out.failures.push({ check: 'aria-state', selector: describe(el), message: `role="${role}" needs aria-checked` });
      }
      if (role === 'tab' && !el.hasAttribute('aria-selected')) {
        out.failures.push({ check: 'aria-state', selector: describe(el), message: 'role="tab" needs aria-selected' });
      }
      if (role === 'button' && tag !== 'button' && !el.hasAttribute('tabindex')) {
        out.failures.push({ check: 'keyboard-reachable', selector: describe(el), message: 'role="button" element is not focusable (needs tabindex="0")' });
      }
    }
    out.stats.interactiveControls = checked;
  }

  // ---- ARIA roles and required states in the live DOM ---------------------
  {
    const validRoles = new Set(options.roles || []);
    for (const el of document.querySelectorAll('[role]')) {
      const role = (el.getAttribute('role') || '').trim().split(/\s+/)[0];
      if (validRoles.size && role && !validRoles.has(role)) {
        out.failures.push({ check: 'aria-role', selector: describe(el), message: `unknown ARIA role "${role}"` });
      }
      if (['switch', 'checkbox', 'menuitemcheckbox', 'menuitemradio'].includes(role) && !el.hasAttribute('aria-checked')) {
        out.failures.push({ check: 'aria-state', selector: describe(el), message: `role="${role}" needs aria-checked` });
      }
      if (role === 'tab' && !el.hasAttribute('aria-selected')) {
        out.failures.push({ check: 'aria-state', selector: describe(el), message: 'role="tab" needs aria-selected' });
      }
      if (role === 'slider' && !el.hasAttribute('aria-valuenow') && !el.hasAttribute('aria-valuetext')) {
        out.failures.push({ check: 'aria-state', selector: describe(el), message: 'role="slider" needs aria-valuenow or aria-valuetext' });
      }
      if (role === 'heading' && !el.hasAttribute('aria-level')) {
        out.failures.push({ check: 'aria-state', selector: describe(el), message: 'role="heading" needs aria-level' });
      }
    }
  }

  // ---- pointer targets that are not keyboard reachable --------------------
  {
    const interactiveAncestor = (el) => el.closest('button, a[href], input, select, textarea, summary, label, [contenteditable], [tabindex], [role="button"], [role="tab"], [role="switch"], [role="checkbox"], [role="link"], [role="menuitem"], [role="option"], [role="radio"]');
    for (const el of document.querySelectorAll('body *')) {
      if (!isVisible(el) || interactiveAncestor(el)) continue;
      if (getComputedStyle(el).cursor !== 'pointer') continue;
      if ([...el.children].some(ch => isVisible(ch) && getComputedStyle(ch).cursor === 'pointer')) continue;
      out.warnings.push({ check: 'pointer-target', selector: describe(el), message: 'pointer cursor on a non-interactive element; check keyboard access' });
    }
  }

  // ---- non-text content: SVG images and canvases need a text alternative --
  {
    for (const svg of document.querySelectorAll('svg[role="img"]')) {
      if (svg.closest('[aria-hidden="true"]')) continue;
      const label = (svg.getAttribute('aria-label') || '').trim()
        || (svg.querySelector('title')?.textContent || '').trim();
      if (!label) out.failures.push({ check: 'svg-name', selector: describe(svg), message: 'svg role="img" needs aria-label or <title> (WCAG 1.1.1)' });
    }
    for (const canvas of document.querySelectorAll('canvas')) {
      if (canvas.closest('[aria-hidden="true"]')) continue;
      const label = (canvas.getAttribute('aria-label') || '').trim()
        || (canvas.getAttribute('aria-labelledby') || '').trim()
        || (canvas.textContent || '').trim();
      if (!label) out.failures.push({ check: 'canvas-name', selector: describe(canvas), message: 'canvas needs aria-label or fallback text (WCAG 1.1.1)' });
    }
  }

  // ---- aria-hidden containing focusable elements -------------------------
  {
    for (const hidden of document.querySelectorAll('[aria-hidden="true"]')) {
      const focusable = hidden.querySelector('a[href], button, input, select, textarea, [tabindex]:not([tabindex="-1"])');
      if (focusable) {
        out.failures.push({ check: 'aria-hidden-focus', selector: describe(hidden), message: `focusable element inside aria-hidden: ${describe(focusable)}` });
      }
    }
  }

  // ---- duplicate ids & aria references in the live DOM -------------------
  {
    const ids = new Map();
    for (const el of document.querySelectorAll('[id]')) {
      if (ids.has(el.id)) out.failures.push({ check: 'duplicate-id', selector: describe(el), message: `duplicate id "${el.id}"` });
      else ids.set(el.id, el);
    }
    for (const el of document.querySelectorAll('[aria-labelledby],[aria-describedby],[aria-controls],[aria-activedescendant]')) {
      for (const attr of ['aria-labelledby', 'aria-describedby', 'aria-controls', 'aria-activedescendant']) {
        const value = el.getAttribute(attr);
        if (!value) continue;
        for (const ref of value.split(/\s+/)) {
          if (ref && !ids.has(ref)) {
            out.failures.push({ check: 'aria-ref', selector: describe(el), message: `${attr}="${ref}" does not match an element id` });
          }
        }
      }
    }
  }

  // ---- positive tabindex --------------------------------------------------
  {
    for (const el of document.querySelectorAll('[tabindex]')) {
      const value = parseInt(el.getAttribute('tabindex'), 10);
      if (Number.isFinite(value) && value > 0) {
        out.failures.push({ check: 'positive-tabindex', selector: describe(el), message: `positive tabindex=${value} breaks natural focus order (WCAG 2.4.3)` });
      }
    }
  }

  // ---- heading structure --------------------------------------------------
  {
    let previous = 0;
    const headings = [...document.querySelectorAll('h1, h2, h3, h4, h5, h6')];
    if (!headings.some(el => el.tagName === 'H1')) {
      out.warnings.push({ check: 'page-heading', selector: 'html', message: 'no h1 heading in the document' });
    }
    for (const el of headings) {
      if (!isVisible(el)) continue;
      const level = Number(el.tagName[1]);
      if (previous && level > previous + 1) {
        out.warnings.push({ check: 'heading-order', selector: describe(el), message: `heading jumps from h${previous} to h${level}: ${(el.textContent || '').trim().slice(0, 40)}` });
      }
      previous = level;
    }
  }

  // ---- landmarks ----------------------------------------------------------
  {
    const mainCount = document.querySelectorAll('main, [role="main"]').length;
    if (mainCount !== 1) out.failures.push({ check: 'landmark-main', selector: 'html', message: `expected exactly one main landmark, found ${mainCount}` });
  }

  // ---- 320px reflow -------------------------------------------------------
  if (options.checkReflow) {
    const width = window.innerWidth;
    const overflow = [];
    for (const el of document.querySelectorAll('body *')) {
      if (!isVisible(el)) continue;
      const cs = getComputedStyle(el);
      if (cs.position === 'fixed') continue;
      const r = el.getBoundingClientRect();
      if (r.right > width + 1 || r.left < -1) {
        // Ignore elements inside a horizontally scrollable container.
        let scrollable = false;
        let p = el.parentElement;
        while (p && p !== document.body) {
          const pcs = getComputedStyle(p);
          if ((pcs.overflowX === 'auto' || pcs.overflowX === 'scroll' || pcs.overflowX === 'hidden') && p.scrollWidth <= p.clientWidth + 1) { scrollable = true; break; }
          if (pcs.overflowX === 'auto' || pcs.overflowX === 'scroll') { scrollable = true; break; }
          p = p.parentElement;
        }
        if (!scrollable) overflow.push({ selector: describe(el), right: Math.round(r.right) });
      }
    }
    if (document.documentElement.scrollWidth > width + 1) {
      out.failures.push({ check: 'reflow', selector: 'html', message: `horizontal scroll at ${width}px viewport (scrollWidth ${document.documentElement.scrollWidth})`, offenders: overflow.slice(0, 6) });
    }
  }

  return out;
}
"""


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def start_server(root: Path):
    handler = functools.partial(QuietHandler, directory=str(root))
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


THEMES = {
    "light": {"theme": "light", "contrast": False},
    "dark": {"theme": "dark", "contrast": False},
    "high-light": {"theme": "light", "contrast": True},
    "high-dark": {"theme": "dark", "contrast": True},
}


def _aggregate(items):
    """Collapse identical findings across themes/panels into one entry."""
    grouped = {}
    for item in items:
        key = (item.get("check"), item.get("selector"), item.get("message") or item.get("visible") or item.get("text"))
        entry = grouped.setdefault(key, dict(item, states=[], count=0))
        entry["count"] += 1
        state = item.get("state")
        if state and state not in entry["states"]:
            entry["states"].append(state)
        entry.pop("state", None)
    return list(grouped.values())


def browser_checks(root: Path, page_rel: str, verbose=False):
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # pragma: no cover - optional dependency
        print(f"SKIP  browser checks ({exc})")
        return None

    is_app = page_rel.endswith("app/index.html")
    server = start_server(root)
    base = f"http://127.0.0.1:{server.server_address[1]}/"
    url = base + page_rel
    result = {"failures": [], "warnings": [], "stats": {}, "states": 0}
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                for theme_name, theme in THEMES.items():
                    context = browser.new_context(viewport={"width": 1400, "height": 900})
                    context.add_init_script(
                        "try { localStorage.setItem('eqe.prefs', %s); } catch (e) {}"
                        % json.dumps(json.dumps(theme))
                    )
                    page = context.new_page()
                    page.set_default_timeout(4000)
                    errors = []
                    page.on("pageerror", lambda exc: errors.append(str(exc)))
                    page.goto(url, wait_until="domcontentloaded")
                    page.wait_for_timeout(900 if is_app else 350)

                    def audit_state(label):
                        data = page.evaluate(PAGE_JS, {"checkReflow": False, "roles": sorted(ARIA_ROLES)})
                        result["states"] += 1
                        for item in data["failures"]:
                            item["state"] = f"{theme_name}:{label}"
                            item["page"] = page_rel
                            result["failures"].append(item)
                        for item in data["warnings"]:
                            item["state"] = f"{theme_name}:{label}"
                            item["page"] = page_rel
                            result["warnings"].append(item)
                        for key, value in data["stats"].items():
                            result["stats"][key] = max(result["stats"].get(key, 0), value)

                    if is_app:
                        panels = page.locator(".mode-tab[data-panel]")
                        names = [panels.nth(i).get_attribute("data-panel") for i in range(panels.count())]
                        for name in names:
                            page.locator(f'.mode-tab[data-panel="{name}"]').first.click()
                            page.wait_for_timeout(220)
                            audit_state(f"panel:{name}")
                        page.locator('.mode-tab[data-panel="equation"]').first.click()
                        page.wait_for_timeout(150)
                        for opener, label in (("#btn-settings", "prefs-dialog"), ("#btn-help", "help-dialog"), ("#btn-export", "export-dialog")):
                            locator = page.locator(opener)
                            if locator.count() and locator.first.is_visible():
                                locator.first.click()
                                page.wait_for_timeout(220)
                                audit_state(label)
                                page.keyboard.press("Escape")
                                page.wait_for_timeout(160)
                    else:
                        audit_state("default")
                    if errors:
                        result["failures"].append({
                            "page": page_rel, "state": f"{theme_name}:runtime",
                            "check": "page-errors", "selector": "window",
                            "message": "; ".join(errors[:3]),
                        })
                    context.close()
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
    result["failures"] = _aggregate(result["failures"])
    result["warnings"] = _aggregate(result["warnings"])
    return result


def focus_checks(root: Path, page_rel="app/index.html", limit=700, verbose=False):
    """Keyboard walk: focus visibility, focus order and dialog focus trap."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return None
    server = start_server(root)
    url = f"http://127.0.0.1:{server.server_address[1]}/{page_rel}"
    failures, warnings = [], []
    steps = 0
    reached_end = False
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                context = browser.new_context(viewport={"width": 1400, "height": 900})
                page = context.new_page()
                page.goto(url, wait_until="domcontentloaded")
                page.wait_for_timeout(1000)
                page.evaluate(
                    """() => {
                      if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
                      document.body.setAttribute('tabindex', '-1');
                      document.body.focus();
                      document.body.removeAttribute('tabindex');
                      window.scrollTo(0, 0);
                    }"""
                )
                previous_name = ""
                stuck = 0
                for i in range(limit):
                    page.keyboard.press("Tab")
                    page.wait_for_timeout(12)
                    info = page.evaluate(
                        """() => {
                          const el = document.activeElement;
                          if (!el || el === document.body || el === document.documentElement) return null;
                          if (el.dataset && el.dataset.a11yWalk) {
                            let label = el.tagName.toLowerCase();
                            if (el.id) label += '#' + el.id;
                            else if (typeof el.className === 'string' && el.className.trim()) label += '.' + el.className.trim().split(/\\s+/).slice(0, 2).join('.');
                            return { repeated: true, name: label };
                          }
                          if (el.dataset) el.dataset.a11yWalk = '1';
                          const cs = getComputedStyle(el);
                          const r = el.getBoundingClientRect();
                          let node = el, hidden = false;
                          while (node && node.nodeType === 1) {
                            if (node.getAttribute && node.getAttribute('aria-hidden') === 'true') hidden = true;
                            node = node.parentElement;
                          }
                          let name = el.tagName.toLowerCase();
                          if (el.id) name += '#' + el.id;
                          else if (typeof el.className === 'string' && el.className.trim()) name += '.' + el.className.trim().split(/\\s+/).slice(0, 2).join('.');
                          return {
                            name, hidden,
                            outlineWidth: parseFloat(cs.outlineWidth) || 0,
                            outlineStyle: cs.outlineStyle,
                            outlineColor: cs.outlineColor,
                            boxShadow: cs.boxShadow,
                            rect: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)],
                            visible: r.width > 0 && r.height > 0,
                          };
                        }"""
                    )
                    steps += 1
                    if info is None:
                        # Focus left the document (browser chrome): the walk reached the end.
                        reached_end = True
                        break
                    if info.get("repeated"):
                        if info["name"] == previous_name:
                            # Composite widgets (the equation canvas) keep DOM focus
                            # while Tab moves between internal slots; allow that as
                            # long as focus eventually leaves.
                            stuck += 1
                            if stuck > 400:
                                failures.append({
                                    "check": "focus-trap", "selector": info["name"],
                                    "message": "Tab does not leave this control after 400 presses (keyboard trap)",
                                })
                                break
                            continue
                        failures.append({
                            "check": "focus-cycle", "selector": info["name"],
                            "message": "Tab returns to an already focused control before reaching the end of the page",
                        })
                        break
                    previous_name = info["name"]
                    stuck = 0
                    if info["hidden"]:
                        failures.append({"check": "focus-hidden", "selector": info["name"], "message": "focused element is inside aria-hidden content"})
                    if not info["visible"]:
                        failures.append({"check": "focus-invisible", "selector": info["name"], "message": "focused element has no layout box"})
                    has_outline = info["outlineStyle"] not in ("none", "") and info["outlineWidth"] >= 2
                    has_shadow = info["boxShadow"] not in ("none", "")
                    if not has_outline and not has_shadow:
                        failures.append({
                            "check": "focus-visible", "selector": info["name"],
                            "message": f"no visible focus indicator (outline {info['outlineWidth']}px {info['outlineStyle']}, shadow {info['boxShadow']})",
                        })
                    elif has_outline:
                        ratio = page.evaluate(
                            """(color) => {
                              const parse = v => { const m = String(v).match(/rgba?\\(([^)]+)\\)/); if (!m) return null; const p = m[1].split(/[ ,\\/]+/).filter(Boolean).map(Number); return {r:p[0],g:p[1],b:p[2],a:p.length>3?p[3]:1}; };
                              const lin = v => { v/=255; return v <= 0.03928 ? v/12.92 : Math.pow((v+0.055)/1.055,2.4); };
                              const lum = c => 0.2126*lin(c.r)+0.7152*lin(c.g)+0.0722*lin(c.b);
                              const fg = parse(color); if (!fg) return 99;
                              let node = document.activeElement ? document.activeElement.parentElement : null;
                              let bg = null;
                              while (node && node.nodeType === 1) {
                                const cs = getComputedStyle(node);
                                const c = parse(cs.backgroundColor);
                                if (c && c.a >= 1) { bg = c; break; }
                                node = node.parentElement;
                              }
                              if (!bg) bg = {r:255,g:255,b:255,a:1};
                              const l1 = lum(fg), l2 = lum(bg);
                              return (Math.max(l1,l2)+0.05)/(Math.min(l1,l2)+0.05);
                            }""",
                            info["outlineColor"],
                        )
                        if ratio is not None and ratio < 2.9:
                            warnings.append({
                                "check": "focus-contrast", "selector": info["name"],
                                "message": f"focus outline contrast {round(ratio, 2)}:1 against background (WCAG 1.4.11 wants 3:1)",
                            })

                # Dialog focus trap: export modal.
                page.goto(url, wait_until="domcontentloaded")
                page.wait_for_timeout(800)
                opener = page.locator("#btn-export")
                if opener.count():
                    opener.first.click()
                    page.wait_for_timeout(250)
                    inside = page.evaluate("!!document.activeElement.closest('.modal')")
                    if not inside:
                        failures.append({"check": "dialog-focus", "selector": "#modal", "message": "focus does not move into the dialog when it opens"})
                    escaped = False
                    for _ in range(14):
                        page.keyboard.press("Tab")
                        page.wait_for_timeout(10)
                        if not page.evaluate("!!document.activeElement.closest('.modal')"):
                            escaped = True
                            break
                    if escaped:
                        failures.append({"check": "dialog-focus-trap", "selector": "#modal", "message": "Tab leaves the open modal dialog"})
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(200)
                    hidden = page.evaluate("document.querySelector('#modal-backdrop').hidden")
                    if not hidden:
                        failures.append({"check": "dialog-escape", "selector": "#modal", "message": "Escape does not close the modal dialog"})
                    restored = page.evaluate("document.activeElement && document.activeElement.id")
                    if restored != "btn-export":
                        warnings.append({"check": "dialog-focus-restore", "selector": "#modal", "message": f"focus returns to {restored!r} instead of the opener"})
                # Reflow at 320 px.
                page.set_viewport_size({"width": 320, "height": 720})
                page.wait_for_timeout(350)
                reflow = page.evaluate(PAGE_JS, {"checkReflow": True, "roles": sorted(ARIA_ROLES)})
                for item in reflow["failures"]:
                    if item.get("check") == "reflow":
                        failures.append({"check": "reflow", "selector": item["selector"], "message": item["message"], "offenders": item.get("offenders", [])})
                context.close()
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
    return {"steps": steps, "reachedEnd": reached_end, "failures": failures, "warnings": warnings}


DEFAULT_PAGES = [
    "app/index.html",
    "tests/fixtures/a11y-demo/index.html",
    "office/word-addin/taskpane.html",
    "office/powerpoint-addin/taskpane.html",
    "integrations/google-docs/Sidebar.html",
]


def _print_item(prefix, item):
    check = item.get("check")
    selector = item.get("selector", "")
    state = ",".join(item.get("states", [])) if item.get("states") else item.get("state", "")
    detail = item.get("message") or ""
    if check == "contrast":
        detail = f"{item.get('ratio')} < {item.get('required')} ({item.get('color')} on {item.get('background')}) {item.get('text', '')!r}"
    elif check == "label-in-name":
        detail = f"name {item.get('name')!r} lacks visible text {item.get('visible')!r}"
    elif check == "control-name":
        detail = "control has no accessible name"
    print(f"  {prefix} [{check}] {selector} ({state}){': ' + detail if detail else ''}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Formularly WCAG 2.1 AA oriented accessibility audit")
    parser.add_argument("--root", default=None, help="project root (default: parent of scripts/)")
    parser.add_argument("--page", action="append", default=None, help="page path relative to root (repeatable)")
    parser.add_argument("--no-browser", action="store_true", help="run static checks only")
    parser.add_argument("--json", default=None, help="write the full report as JSON")
    parser.add_argument("--verbose", "-v", action="store_true")
    args = parser.parse_args(argv)

    here = Path(__file__).resolve()
    root = Path(args.root).resolve() if args.root else here.parent.parent
    pages = args.page if args.page else None

    static_pages, static_findings = collect_static(root)
    errors = [f for f in static_findings if f["severity"] == "error"]
    warnings = [f for f in static_findings if f["severity"] != "error"]
    print(f"Static markup: {len(static_pages)} HTML files, {len(errors)} error(s), {len(warnings)} warning(s)")
    for item in static_findings:
        if item["severity"] != "error" and not args.verbose:
            continue
        tag = "FAIL" if item["severity"] == "error" else "WARN"
        print(f"  {tag} [{item['check']}] {item['file']}:{item['line']} {item['element']} — {item['message']}")

    report = {
        "root": str(root),
        "static": {"pages": len(static_pages), "findings": static_findings},
        "browser": {},
        "focus": None,
    }

    browser_failures = 0
    if not args.no_browser:
        browser_pages = pages or DEFAULT_PAGES
        for rel in browser_pages:
            if not (root / rel).exists():
                print(f"SKIP  {rel}: file not found")
                continue
            print(f"Browser: auditing {rel} ...")
            data = browser_checks(root, rel)
            if data is None:
                print("SKIP  Playwright is not installed; browser checks were not run.")
                break
            report["browser"][rel] = data
            browser_failures += len(data["failures"])
            states = ", ".join(f"{k}={v}" for k, v in data["stats"].items())
            print(f"  {data['states']} states across {len(THEMES)} themes; {len(data['failures'])} failure(s), {len(data['warnings'])} warning(s); {states}")
            for item in data["failures"]:
                _print_item("FAIL", item)
            if args.verbose:
                for item in data["warnings"]:
                    _print_item("WARN", item)

        if (root / "app/index.html").exists() and (not pages or "app/index.html" in pages):
            print("Keyboard: focus walk and dialog checks on app/index.html ...")
            focus = focus_checks(root, "app/index.html", verbose=args.verbose)
            if focus is not None:
                report["focus"] = focus
                end_note = "reached end of document" if focus.get("reachedEnd") else "stopped at the step limit"
                print(f"  {focus['steps']} focus steps ({end_note}); {len(focus['failures'])} failure(s), {len(focus['warnings'])} warning(s)")
                for item in focus["failures"]:
                    print(f"  FAIL [{item['check']}] {item['selector']}: {item['message']}")
                for item in focus["warnings"]:
                    print(f"  WARN [{item['check']}] {item['selector']}: {item['message']}")

    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Report written to {args.json}")

    total_failures = len(errors) + browser_failures + (len(report["focus"]["failures"]) if report["focus"] else 0)
    print(f"\n{'PASS' if total_failures == 0 else 'FAIL'}: {total_failures} failing check(s)")
    return 0 if total_failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
