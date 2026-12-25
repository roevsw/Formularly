#!/usr/bin/env python3
"""Check that this computer and this checkout are ready for the Office add-ins.

The checker inspects the Word and PowerPoint manifests, the files they point at,
the local HTTPS/HTTP server, the development certificate and the system
registration for formularly:// links and .eqe files. It runs the same checks on
every operating system; checks that need Windows or macOS report SKIP elsewhere.
Nothing here needs Microsoft Word or PowerPoint: those steps are in
docs/TEST-PLAN-WORD-POWERPOINT.md.

Examples:
  python scripts/office/office_doctor.py
  python scripts/office/office_doctor.py --https
  python scripts/office/office_doctor.py --live https://localhost:8443
  python scripts/office/office_doctor.py --json > readiness.json
"""
from __future__ import annotations

import argparse
import atexit
import html.parser
import io
import json
import os
import plistlib
import re
import shutil
import socket
import ssl
import struct
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import office_cert  # noqa: E402  (same directory as this script)

WORD_MANIFEST = 'office/word-addin/manifest.xml'
POWERPOINT_MANIFEST = 'office/powerpoint-addin/manifest.xml'
OFFICE_JS = 'https://appsforoffice.microsoft.com/lib/1/hosted/office.js'
EXPECTED_PANES = {
    'word': {
        'html': 'office/word-addin/taskpane.html',
        'ids': ('latex', 'display', 'preview', 'btn-insert', 'btn-update', 'btn-load', 'host-badge', 'status', 'msg', 'eq-id', 'rev'),
        'module': 'office/shared/word-addin.js',
    },
    'powerpoint': {
        'html': 'office/powerpoint-addin/taskpane.html',
        'ids': ('latex', 'preview', 'btn-slide', 'btn-meta', 'btn-load', 'host-badge', 'status', 'msg'),
        'module': 'office/shared/pptx-addin.js',
    },
}

STATUS_ORDER = {'FAIL': 0, 'WARN': 1, 'PASS': 2, 'SKIP': 3}


class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def add(self, group: str, status: str, check_id: str, title: str, detail: str = '') -> None:
        self.checks.append({'group': group, 'status': status, 'id': check_id, 'title': title, 'detail': detail})

    def ok(self, group: str, check_id: str, title: str, detail: str = '') -> None:
        self.add(group, 'PASS', check_id, title, detail)

    def fail(self, group: str, check_id: str, title: str, detail: str = '') -> None:
        self.add(group, 'FAIL', check_id, title, detail)

    def warn(self, group: str, check_id: str, title: str, detail: str = '') -> None:
        self.add(group, 'WARN', check_id, title, detail)

    def skip(self, group: str, check_id: str, title: str, detail: str = '') -> None:
        self.add(group, 'SKIP', check_id, title, detail)

    def check(self, group: str, check_id: str, title: str, condition: bool, detail: str = '') -> bool:
        (self.ok if condition else self.fail)(group, check_id, title, detail)
        return bool(condition)

    def counts(self) -> dict:
        counts = {'pass': 0, 'fail': 0, 'warn': 0, 'skip': 0, 'total': len(self.checks)}
        for item in self.checks:
            key = item['status'].lower()
            counts[key] = counts.get(key, 0) + 1
        return counts


# --- small helpers --------------------------------------------------------------


def _local(tag: str) -> str:
    return tag.rsplit('}', 1)[-1].lower()


def _elements(root, name: str):
    return [el for el in root.iter() if _local(el.tag) == name.lower()]


def _first(root, name: str):
    found = _elements(root, name)
    return found[0] if found else None


def _text(el) -> str:
    return (el.text or '').strip() if el is not None else ''


def _attr(el, name: str) -> str:
    for key, value in el.attrib.items():
        if key.rsplit('}', 1)[-1].lower() == name.lower():
            return value
    return ''


def _origin(url: str) -> tuple[str, str, int | None]:
    parsed = urllib.parse.urlsplit(url)
    port = parsed.port
    if port is None and parsed.scheme == 'https':
        port = 443
    if port is None and parsed.scheme == 'http':
        port = 80
    return parsed.scheme, (parsed.hostname or '').lower(), port


def _is_guid(value: str) -> bool:
    try:
        uuid.UUID(value.strip())
        return True
    except (ValueError, AttributeError, TypeError):
        return False


def _png_size(data: bytes) -> tuple[int, int] | None:
    if len(data) < 24 or data[:8] != b'\x89PNG\r\n\x1a\n' or data[12:16] != b'IHDR':
        return None
    width, height = struct.unpack('>II', data[16:24])
    return int(width), int(height)


def _read_version(repo: Path) -> tuple[str, str]:
    init = repo / 'equation_editor' / '__init__.py'
    if init.exists():
        match = re.search(r"""__version__\s*=\s*['"]([^'"]+)['"]""", init.read_text(encoding='utf-8', errors='replace'))
        if match:
            return match.group(1), str(init.relative_to(repo))
    package = repo / 'package.json'
    if package.exists():
        try:
            data = json.loads(package.read_text(encoding='utf-8'))
            if data.get('version'):
                return str(data['version']), 'package.json'
        except Exception:
            pass
    return '', ''


def url_to_repo_file(url: str, repo: Path) -> Path | None:
    """Map a manifest URL to the file this checkout serves for it."""
    parsed = urllib.parse.urlsplit(url)
    path = urllib.parse.unquote(parsed.path or '/')
    if path.startswith('/office/'):
        target = (repo / 'office' / path[len('/office/'):]).resolve()
        base = (repo / 'office').resolve()
    elif path.startswith('/app/'):
        target = (repo / 'app' / path[len('/app/'):]).resolve()
        base = (repo / 'app').resolve()
    elif path == '/':
        target = (repo / 'app' / 'index.html').resolve()
        base = (repo / 'app').resolve()
    else:
        target = (repo / 'app' / path.lstrip('/')).resolve()
        base = (repo / 'app').resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return None
    return target


def rewrite_url(url: str, origin: str) -> str:
    """Point a manifest URL at the origin of a running server, keeping path and query."""
    parsed = urllib.parse.urlsplit(url)
    base = urllib.parse.urlsplit(origin)
    path = parsed.path or '/'
    if base.path and base.path != '/':
        path = base.path.rstrip('/') + path
    return urllib.parse.urlunsplit((base.scheme, base.netloc, path, parsed.query, ''))


# --- manifest validation --------------------------------------------------------


def _collect_manifest_urls(root) -> list[tuple[str, str, str]]:
    """Return (context, url, kind) for every URL-valued item in a manifest."""
    urls: list[tuple[str, str, str]] = []
    for name in ('SourceLocation', 'IconUrl', 'HighResolutionIconUrl', 'SupportUrl'):
        for el in _elements(root, name):
            value = _text(el) or _attr(el, 'DefaultValue')
            if value:
                urls.append((name, value, name))
    for el in _elements(root, 'AppDomain'):
        value = _text(el)
        if value:
            urls.append(('AppDomain', value, 'AppDomain'))
    for el in _elements(root, 'Url'):
        value = _attr(el, 'DefaultValue')
        if value:
            urls.append(('Resource url %s' % _attr(el, 'id'), value, 'Url'))
    for el in _elements(root, 'Image'):
        value = _attr(el, 'DefaultValue')
        if value and value.startswith(('http://', 'https://')):
            urls.append(('Resource image %s' % _attr(el, 'id'), value, 'Image'))
    return urls


def validate_manifest(report: Report, repo: Path, manifest_rel: str, expected_host: str,
                      base_url: str, expect_version: str) -> dict:
    group = 'manifest:' + expected_host.lower()
    path = repo / manifest_rel
    result: dict = {'path': path, 'urls': [], 'ids': [], 'version': '', 'id': ''}
    if not path.is_file():
        report.fail(group, 'manifest.%s.exists' % expected_host.lower(), 'Manifest file exists', str(path))
        return result
    raw = path.read_text(encoding='utf-8', errors='replace')
    try:
        import xml.etree.ElementTree as ET

        root = ET.fromstring(raw)
    except Exception as exc:
        report.fail(group, 'manifest.%s.xml' % expected_host.lower(), 'Manifest is well-formed XML', str(exc))
        return result
    report.ok(group, 'manifest.%s.xml' % expected_host.lower(), 'Manifest is well-formed XML', manifest_rel)

    report.check(group, 'manifest.%s.root' % expected_host.lower(), 'Root element is OfficeApp',
                 _local(root.tag) == 'officeapp', 'found <%s>' % _local(root.tag))
    xsi_type = ''
    for key, value in root.attrib.items():
        if key.rpartition('}')[2].lower() == 'type':
            xsi_type = value
    report.check(group, 'manifest.%s.type' % expected_host.lower(), 'xsi:type is TaskPaneApp',
                 xsi_type.endswith('TaskPaneApp'), xsi_type or 'missing')
    report.check(group, 'manifest.%s.namespace' % expected_host.lower(), 'Office app namespace is declared',
                 'schemas.microsoft.com/office/appforoffice' in root.tag, root.tag)

    manifest_id = _text(_first(root, 'Id'))
    result['id'] = manifest_id
    report.check(group, 'manifest.%s.id' % expected_host.lower(), 'Id is a GUID', _is_guid(manifest_id), manifest_id or 'missing')

    version = _text(_first(root, 'Version'))
    result['version'] = version
    report.check(group, 'manifest.%s.version.format' % expected_host.lower(), 'Version has four numeric parts',
                 bool(re.fullmatch(r'\d+\.\d+\.\d+\.\d+', version)), version or 'missing')
    if expect_version:
        report.check(group, 'manifest.%s.version.match' % expected_host.lower(),
                     'Version matches the application version', version == expect_version,
                     'manifest %s, application %s' % (version or '?', expect_version))
    else:
        report.skip(group, 'manifest.%s.version.match' % expected_host.lower(), 'Version matches the application version',
                    'no application version could be read')

    hosts = [name for name in (_attr(el, 'Name') for el in _elements(root, 'Host')) if name]
    report.check(group, 'manifest.%s.host' % expected_host.lower(), 'Host is %s' % expected_host,
                 expected_host in hosts, 'hosts: %s' % (', '.join(hosts) or 'none'))

    permissions = _text(_first(root, 'Permissions'))
    report.check(group, 'manifest.%s.permissions' % expected_host.lower(), 'Permissions allow document edits',
                 permissions == 'ReadWriteDocument', permissions or 'missing')

    for label in ('ProviderName', 'DisplayName', 'Description', 'DefaultLocale'):
        element = _first(root, label)
        value = _text(element) or _attr(element, 'DefaultValue')
        report.check(group, 'manifest.%s.%s' % (expected_host.lower(), label.lower()), '%s is present' % label,
                     bool(value), value[:70])

    # Origins and local files for every URL in the manifest.
    urls = _collect_manifest_urls(root)
    result['urls'] = urls
    base_origin = _origin(base_url)
    allowed_origins = {base_origin, ('https' if base_origin[0] == 'https' else base_origin[0],
                                     '127.0.0.1', base_origin[2])}
    bad_scheme = []
    bad_origin = []
    missing_files = []
    icon_mismatch = []
    page_urls = []
    for context, url, kind in urls:
        scheme, host, port = _origin(url)
        if scheme != 'https':
            bad_scheme.append('%s=%s' % (context, url))
            continue
        if (scheme, host, port) not in allowed_origins:
            bad_origin.append('%s=%s' % (context, url))
            continue
        if kind in ('SourceLocation', 'Url', 'Image') or context in ('IconUrl', 'HighResolutionIconUrl'):
            local = url_to_repo_file(url, repo)
            if local is None or not local.is_file():
                missing_files.append('%s -> %s' % (context, url))
                continue
            if kind in ('SourceLocation', 'Url'):
                page_urls.append((context, url))
            if local.suffix.lower() == '.png':
                size = _png_size(local.read_bytes())
                wanted = None
                if context.startswith('Resource image'):
                    wanted = None
                name_match = re.search(r'icon-(\d+)', local.name)
                if name_match:
                    wanted = int(name_match.group(1))
                if size and wanted and size != (wanted, wanted):
                    icon_mismatch.append('%s is %dx%d, expected %dx%d' % (local.name, size[0], size[1], wanted, wanted))
    report.check(group, 'manifest.%s.https' % expected_host.lower(), 'Every URL uses https://',
                 not bad_scheme, '; '.join(bad_scheme[:4]) or '%d URLs checked' % len(urls))
    report.check(group, 'manifest.%s.origin' % expected_host.lower(), 'Every URL uses the expected origin (%s)' % base_url,
                 not bad_origin, '; '.join(bad_origin[:4]) or 'all on the expected host')
    report.check(group, 'manifest.%s.files' % expected_host.lower(), 'Every referenced file exists in the checkout',
                 not missing_files, '; '.join(missing_files[:4]) or '%d URLs resolve to files' % len(page_urls))
    report.check(group, 'manifest.%s.icons' % expected_host.lower(), 'Icon PNG sizes match their names',
                 not icon_mismatch, '; '.join(icon_mismatch[:4]) or 'all icon sizes match')

    # VersionOverrides: ribbon commands and resource references.
    overrides = _elements(root, 'VersionOverrides')
    report.check(group, 'manifest.%s.overrides' % expected_host.lower(), 'VersionOverrides is present', bool(overrides),
                 '%d block(s)' % len(overrides))
    elements = list(root.iter())
    resids = sorted({value for el in elements for key, value in el.attrib.items()
                     if key.rsplit('}', 1)[-1].lower() == 'resid' and value})
    resource_ids = set()
    for el in elements:
        if _local(el.tag) in ('string', 'image', 'url') and _attr(el, 'id'):
            resource_ids.add(_attr(el, 'id'))
    missing_resids = [resid for resid in resids if resid not in resource_ids]
    report.check(group, 'manifest.%s.resources' % expected_host.lower(), 'Every resid resolves to a resource',
                 bool(resids) and not missing_resids,
                 ('missing: ' + ', '.join(missing_resids[:6])) if missing_resids else '%d resids, %d resources' % (len(resids), len(resource_ids)))
    controls = [el for el in elements if _local(el.tag) == 'control']
    report.check(group, 'manifest.%s.controls' % expected_host.lower(), 'Ribbon commands are defined',
                 len(controls) >= 2, '%d controls' % len(controls))
    surfaces = [el for el in elements if _local(el.tag) == 'extensionpoint' and 'primarycommandsurface' in _attr(el, 'type').lower()]
    report.check(group, 'manifest.%s.surface' % expected_host.lower(), 'Primary command surface is declared',
                 bool(surfaces), '%d extension point(s)' % len(surfaces))
    return result


# --- task pane pages ------------------------------------------------------------


class _AssetCollector(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: set[str] = set()
        self.assets: list[tuple[str, str]] = []
        self.scripts: list[str] = []

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if attr.get('id'):
            self.ids.add(attr['id'])
        if tag == 'script' and attr.get('src'):
            self.scripts.append(attr['src'])
            self.assets.append(('script', attr['src']))
        if tag == 'link' and attr.get('href'):
            self.assets.append(('link', attr['href']))
        if tag == 'img' and attr.get('src'):
            self.assets.append(('img', attr['src']))


def check_taskpane(report: Report, repo: Path, host: str, manifest: dict) -> None:
    group = 'taskpane:' + host
    info = EXPECTED_PANES[host]
    pages: list[str] = []
    for context, url, kind in manifest.get('urls', []):
        if kind in ('SourceLocation', 'Url') and url.lower().endswith(('.html', '.htm')):
            local = url_to_repo_file(url, repo)
            if local is not None and local.is_file() and str(local) not in [str(p) for p in pages]:
                pages.append(str(local))
    expected_html = (repo / info['html']).resolve()
    if str(expected_html) not in pages and expected_html.is_file():
        pages.insert(0, str(expected_html))
    if not pages:
        report.fail(group, 'taskpane.%s.pages' % host, 'Task pane pages found', info['html'])
        return
    report.ok(group, 'taskpane.%s.pages' % host, 'Task pane pages found', '%d page(s)' % len(pages))
    shared_ids: set[str] = set()
    for page in pages:
        page_path = Path(page)
        collector = _AssetCollector()
        try:
            collector.feed(page_path.read_text(encoding='utf-8', errors='replace'))
        except Exception as exc:
            report.fail(group, 'taskpane.%s.%s.parse' % (host, page_path.name), 'Task pane HTML parses', str(exc))
            continue
        report.check(group, 'taskpane.%s.%s.officejs' % (host, page_path.name), 'Loads the Office.js runtime',
                     OFFICE_JS in collector.scripts, ', '.join(collector.scripts)[:120] or 'no script tags')
        missing = []
        external = []
        for _tag, ref in collector.assets:
            if ref.startswith(('http://', 'https://', '//', 'data:', '#')):
                external.append(ref)
                continue
            target = (page_path.parent / ref.split('?', 1)[0].split('#', 1)[0]).resolve()
            if not target.is_file():
                missing.append(ref)
        report.check(group, 'taskpane.%s.%s.assets' % (host, page_path.name), 'Relative scripts and styles exist',
                     not missing, ('missing: ' + ', '.join(missing[:5])) if missing else '%d local asset(s)' % (len(collector.assets) - len(external)))
        if page_path.name == 'taskpane.html':
            shared_ids = collector.ids
    wanted = [item for item in EXPECTED_PANES[host]['ids'] if item not in shared_ids]
    report.check(group, 'taskpane.%s.ids' % host, 'Task pane exposes the elements its script uses',
                 not wanted, ('missing: ' + ', '.join(wanted)) if wanted else '%d element ids present' % len(EXPECTED_PANES[host]['ids']))
    module = repo / info['module']
    report.check(group, 'taskpane.%s.module' % host, 'Shared add-in module exists',
                 module.is_file(), str(module.relative_to(repo)) if module.is_file() else str(info['module']))


# --- HTTP service ---------------------------------------------------------------


def http_request(url: str, method: str = 'GET', payload: dict | None = None, cafile: str | None = None,
                 timeout: float = 20.0) -> tuple[int, dict, bytes]:
    data = None
    headers = {'Accept': '*/*', 'X-Formularly-Client': 'local'}
    if payload is not None:
        data = json.dumps(payload).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    if url.lower().startswith('https://'):
        if cafile:
            context = ssl.create_default_context(cafile=cafile)
        else:
            context = ssl._create_unverified_context()
    else:
        context = None
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


def check_http_service(report: Report, repo: Path, origin: str, manifests: list[tuple[str, dict]],
                       cafile: str | None, timeout: float, expect_version: str) -> None:
    group = 'server'
    try:
        status, headers, body = http_request(origin + '/api/health', cafile=cafile, timeout=timeout)
    except Exception as exc:
        report.fail(group, 'server.reachable', 'Server answers /api/health', '%s (%s)' % (origin, exc))
        return
    report.check(group, 'server.reachable', 'Server answers /api/health', status == 200, 'HTTP %d' % status)
    try:
        health = json.loads(body.decode('utf-8'))
    except Exception as exc:
        report.fail(group, 'server.health.json', 'Health response is JSON', str(exc))
        return
    report.check(group, 'server.health.json', 'Health response is JSON', isinstance(health, dict), 'keys: %s' % ', '.join(sorted(health)[:8]))
    report.check(group, 'server.health.ok', 'Health reports ok', health.get('ok') is True, str(health.get('ok')))
    report.check(group, 'server.health.name', 'Health reports the application name', health.get('name') == 'Formularly', str(health.get('name')))
    server_version = str(health.get('version', ''))
    if expect_version:
        report.check(group, 'server.health.version', 'Server version matches the application version',
                     server_version == expect_version, 'server %s, application %s' % (server_version or '?', expect_version))
    report.check(group, 'server.health.tools', 'Tool registry is exposed', isinstance(health.get('tools'), int) and health.get('tools', 0) > 0,
                 '%s tools' % health.get('tools'))
    report.check(group, 'server.health.mcp', 'MCP metadata is present', isinstance(health.get('mcp'), dict) and bool(health.get('mcp', {}).get('name')),
                 str(health.get('mcp'))[:80])

    # Every manifest page URL must be served with the right content.
    seen: set[str] = set()
    for host, manifest in manifests:
        for context, url, kind in manifest.get('urls', []):
            if kind not in ('SourceLocation', 'Url', 'Image') and context not in ('IconUrl', 'HighResolutionIconUrl'):
                continue
            target = rewrite_url(url, origin)
            if target in seen:
                continue
            seen.add(target)
            parsed_url = urllib.parse.urlsplit(url)
            path = parsed_url.path or '/'
            suffix = ('?' + parsed_url.query) if parsed_url.query else ''
            check_id = 'server.get.%s%s%s' % (host, path, suffix)
            try:
                status, headers, body = http_request(target, cafile=cafile, timeout=timeout)
            except Exception as exc:
                report.fail(group, check_id, 'Serves %s' % path, str(exc))
                continue
            if status != 200:
                report.fail(group, check_id, 'Serves %s' % path, 'HTTP %d' % status)
                continue
            if not body:
                report.fail(group, check_id, 'Serves %s' % path, 'empty body')
                continue
            content_type = headers.get('content-type', '').split(';')[0].strip().lower()
            suffix = Path(path).suffix.lower()
            expected = {'.html': 'text/html', '.htm': 'text/html', '.js': 'javascript', '.mjs': 'javascript',
                        '.css': 'text/css', '.xml': 'xml', '.png': 'image/png', '.json': 'application/json'}.get(suffix)
            type_ok = True
            if expected == 'xml':
                type_ok = 'xml' in content_type
            elif expected == 'javascript':
                type_ok = 'javascript' in content_type or 'ecmascript' in content_type
            elif expected:
                type_ok = content_type == expected
            if not type_ok:
                report.fail(group, check_id + '.type', 'Content type for %s' % path, 'got %s' % (content_type or 'none'))
            elif suffix == '.html':
                text = body.decode('utf-8', errors='replace')
                report.check(group, check_id, 'Serves %s' % path,
                             'office.js' in text or 'Formularly' in text, '%d bytes, %s' % (len(body), content_type))
            elif suffix == '.xml':
                text = body.decode('utf-8', errors='replace')
                report.check(group, check_id, 'Serves %s' % path, '<OfficeApp' in text, '%d bytes, %s' % (len(body), content_type))
            elif suffix == '.png':
                size = _png_size(body)
                report.check(group, check_id, 'Serves %s' % path, size is not None,
                             '%s, %d bytes' % ('%dx%d' % size if size else 'not a PNG', len(body)))
            else:
                report.ok(group, check_id, 'Serves %s' % path, '%d bytes, %s' % (len(body), content_type or 'unknown type'))

    # Shared scripts and styles that the task pane pages load at runtime.
    shared_assets = ['/office/word-addin/commands.js', '/office/powerpoint-addin/commands.js',
                     '/office/shared/word-addin.js', '/office/shared/pptx-addin.js',
                     '/office/shared/calc-panel.js', '/office/shared/selection-office.js',
                     '/office/shared/flat-opc.js', '/office/shared/omml-adapter.js',
                     '/office/shared/preview.js', '/office/shared/taskpane.css']
    for asset in shared_assets:
        try:
            status, headers, body = http_request(origin + asset, cafile=cafile, timeout=timeout)
        except Exception as exc:
            report.fail(group, 'server.asset%s' % asset, 'Serves %s' % asset, str(exc))
            continue
        report.check(group, 'server.asset%s' % asset, 'Serves %s' % asset,
                     status == 200 and bool(body), 'HTTP %d, %d bytes' % (status, len(body)))

    # The application itself and its tool list.
    try:
        status, headers, body = http_request(origin + '/', cafile=cafile, timeout=timeout)
        text = body.decode('utf-8', errors='replace')
        report.check(group, 'server.app', 'Serves the editor page at /',
                     status == 200 and 'formularly' in text.lower(), 'HTTP %d, %d bytes' % (status, len(body)))
    except Exception as exc:
        report.fail(group, 'server.app', 'Serves the editor page at /', str(exc))
    try:
        status, headers, body = http_request(origin + '/api/tools', cafile=cafile, timeout=timeout)
        data = json.loads(body.decode('utf-8')) if status == 200 else {}
        report.check(group, 'server.tools', 'Tool list is served', status == 200 and isinstance(data.get('tools'), list) and len(data.get('tools', [])) > 0,
                     'HTTP %d, %d tools' % (status, len(data.get('tools', [])) if isinstance(data.get('tools'), list) else 0))
    except Exception as exc:
        report.fail(group, 'server.tools', 'Tool list is served', str(exc))

    # Document export used by the PowerPoint task pane.
    sample = {'title': 'Formularly readiness check', 'latex': r'\frac{a}{b} + \sqrt{x^2 + 1}', 'render_fallback': False}
    for endpoint, part_name in (('/api/export/pptx', 'ppt/slides/slide1.xml'), ('/api/export/docx', 'word/document.xml')):
        check_id = 'server.export.%s' % endpoint.rsplit('/', 1)[-1]
        try:
            status, headers, body = http_request(origin + endpoint, method='POST', payload=sample, cafile=cafile, timeout=timeout)
        except Exception as exc:
            report.fail(group, check_id, 'Exports a document through %s' % endpoint, str(exc))
            continue
        if status != 200:
            report.fail(group, check_id, 'Exports a document through %s' % endpoint, 'HTTP %d: %s' % (status, body[:120].decode('utf-8', 'replace')))
            continue
        try:
            with zipfile.ZipFile(io.BytesIO(body)) as archive:
                names = archive.namelist()
                xml_text = archive.read(part_name).decode('utf-8', errors='replace') if part_name in names else ''
            report.check(group, check_id, 'Exports a document through %s' % endpoint,
                         part_name in names and ('oMath' in xml_text), '%d bytes, %s %s' % (
                             len(body), part_name, 'has OMML' if 'oMath' in xml_text else 'lacks OMML'))
        except Exception as exc:
            report.fail(group, check_id, 'Exports a document through %s' % endpoint, 'invalid archive: %s' % exc)


# --- certificate checks ---------------------------------------------------------


def socket_certificate(host: str, port: int, timeout: float = 10.0) -> bytes | None:
    """Fetch the DER certificate a live TLS endpoint presents."""
    raw = None
    try:
        raw = socket.create_connection((host, port), timeout=timeout)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with context.wrap_socket(raw, server_hostname=host) as tls:
            der = tls.getpeercert(binary_form=True)
            return der
    except Exception:
        return None
    finally:
        if raw is not None:
            try:
                raw.close()
            except OSError:
                pass


def check_certificate(report: Report, cert_path: Path | None, key_path: Path | None, live_url: str | None = None) -> None:
    group = 'certificate'
    if cert_path is None or not cert_path.exists():
        report.skip(group, 'cert.files', 'Development certificate exists',
                    'run: python scripts/office/office_cert.py ensure')
        return
    try:
        info = office_cert.read_cert_info(cert_path)
    except Exception as exc:
        report.fail(group, 'cert.parse', 'Certificate can be parsed', str(exc))
        return
    report.ok(group, 'cert.files', 'Development certificate exists', str(cert_path))
    report.check(group, 'cert.san.localhost', 'Certificate covers localhost', 'localhost' in info['dns_names'],
                 'DNS: ' + (', '.join(info['dns_names']) or 'none'))
    report.check(group, 'cert.san.loopback', 'Certificate covers 127.0.0.1', '127.0.0.1' in info['ip_addresses'],
                 'IP: ' + (', '.join(info['ip_addresses']) or 'none'))
    report.check(group, 'cert.expiry', 'Certificate is valid for at least a week', info['days_left'] > 7,
                 'expires in %d days' % info['days_left'])
    report.check(group, 'cert.keybits', 'Certificate key is at least 2048-bit RSA', info['key_bits'] >= 2048,
                 '%d bits' % info['key_bits'])
    if key_path is not None and key_path.exists():
        try:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
            report.ok(group, 'cert.keypair', 'Certificate and private key match', str(key_path))
        except Exception as exc:
            report.fail(group, 'cert.keypair', 'Certificate and private key match', str(exc))
    elif key_path is not None:
        report.fail(group, 'cert.keypair', 'Private key exists', str(key_path))
    if live_url and live_url.lower().startswith('https://'):
        parsed = urllib.parse.urlsplit(live_url)
        der = socket_certificate(parsed.hostname or '127.0.0.1', parsed.port or 443)
        if der is None:
            report.fail(group, 'cert.live', 'TLS endpoint presents a certificate', live_url)
        elif der == info['der']:
            report.ok(group, 'cert.live', 'TLS endpoint presents this certificate', '%s SHA-256 %s' % (live_url, info['sha256'][:16]))
        else:
            live_info = office_cert.read_cert_info(der)
            report.warn(group, 'cert.live', 'TLS endpoint presents this certificate',
                        'endpoint SHA-256 %s differs from %s' % (live_info['sha256'][:16], info['sha256'][:16]))
    trusted, detail = office_cert.is_trusted(cert_path)
    if trusted is True:
        report.ok(group, 'cert.trusted', 'Certificate is trusted for this user', detail)
    elif trusted is False:
        report.warn(group, 'cert.trusted', 'Certificate is trusted for this user',
                    detail + '; run: python scripts/office/office_cert.py trust')
    else:
        report.skip(group, 'cert.trusted', 'Certificate is trusted for this user', detail)


# --- system registration for formularly:// and .eqe -----------------------------


def _read_desktop_exec(desktop_file: Path) -> str:
    try:
        for line in desktop_file.read_text(encoding='utf-8', errors='replace').splitlines():
            if line.startswith('Exec='):
                return line.split('=', 1)[1].strip()
    except Exception:
        return ''
    return ''


def _find_desktop_file(name: str) -> Path | None:
    if not name:
        return None
    home = Path.home()
    dirs = [home / '.local' / 'share' / 'applications', Path('/usr/local/share/applications'), Path('/usr/share/applications')]
    for directory in os.environ.get('XDG_DATA_DIRS', '').split(':'):
        if directory:
            dirs.append(Path(directory) / 'applications')
    for directory in dirs:
        candidate = directory / name
        if candidate.is_file():
            return candidate
    return None


def check_protocol(report: Report) -> None:
    group = 'protocol'
    if sys.platform == 'win32':
        try:
            import winreg
        except ImportError:
            report.skip(group, 'protocol.windows', 'Windows registration can be read', 'winreg is not available')
            return
        def read_default(root, subkey: str) -> str:
            for view in (0, winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
                try:
                    with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ | view) as handle:
                        value, _kind = winreg.QueryValueEx(handle, '')
                        if value:
                            return str(value)
                except OSError:
                    continue
            return ''
        command = read_default(winreg.HKEY_CURRENT_USER, r'Software\Classes\formularly\shell\open\command')
        if not command:
            command = read_default(winreg.HKEY_CLASSES_ROOT, r'formularly\shell\open\command')
        if command:
            report.ok(group, 'protocol.windows.url', 'formularly:// handler is registered', command)
        else:
            report.warn(group, 'protocol.windows.url', 'formularly:// handler is registered',
                        'not registered yet; install or run the Windows installer/launcher registration')
        progid = read_default(winreg.HKEY_CURRENT_USER, r'Software\Classes\.eqe') or read_default(winreg.HKEY_CLASSES_ROOT, '.eqe')
        eqe_command = ''
        if progid and not progid.startswith('.'):
            eqe_command = (read_default(winreg.HKEY_CURRENT_USER, r'Software\Classes\%s\shell\open\command' % progid)
                           or read_default(winreg.HKEY_CLASSES_ROOT, r'%s\shell\open\command' % progid))
        if eqe_command:
            report.ok(group, 'protocol.windows.eqe', '.eqe file association is registered', '%s -> %s' % (progid, eqe_command))
        else:
            report.warn(group, 'protocol.windows.eqe', '.eqe file association is registered',
                        'not registered yet; double-clicking an .eqe file falls back to the browser')
        return
    if sys.platform == 'darwin':
        candidates = [Path('/Applications/Formularly.app'), Path.home() / 'Applications' / 'Formularly.app']
        found = None
        for candidate in candidates:
            plist = candidate / 'Contents' / 'Info.plist'
            if plist.is_file():
                try:
                    data = plistlib.loads(plist.read_bytes())
                except Exception:
                    continue
                schemes = [scheme for entry in data.get('CFBundleURLTypes', []) for scheme in entry.get('CFBundleURLSchemes', [])]
                extensions = [ext.lower() for entry in data.get('CFBundleDocumentTypes', []) for ext in entry.get('CFBundleTypeExtensions', [])]
                found = (candidate, schemes, extensions)
                break
        if found is None:
            report.warn(group, 'protocol.macos.url', 'Formularly.app declares formularly:// and .eqe',
                        'no Formularly.app found in /Applications or ~/Applications')
            return
        app, schemes, extensions = found
        report.check(group, 'protocol.macos.url', 'Formularly.app declares the formularly:// scheme',
                     'formularly' in [item.lower() for item in schemes], 'schemes: ' + (', '.join(schemes) or 'none'))
        report.check(group, 'protocol.macos.eqe', 'Formularly.app declares the .eqe document type',
                     'eqe' in extensions, 'extensions: ' + (', '.join(extensions) or 'none'))
        return
    # Linux and other freedesktop systems.
    if not shutil.which('xdg-mime'):
        report.skip(group, 'protocol.linux', 'Desktop registration can be read', 'xdg-mime is not installed')
        return
    rc, out = _run_capture(['xdg-mime', 'query', 'default', 'x-scheme-handler/formularly'])
    handler = out.strip().splitlines()[0].strip() if out.strip() else ''
    desktop = _find_desktop_file(handler) if handler else None
    if handler and (desktop is None or _read_desktop_exec(desktop)):
        report.ok(group, 'protocol.linux.url', 'formularly:// handler is registered',
                  '%s (%s)' % (handler, _read_desktop_exec(desktop) if desktop else 'desktop entry'))
    else:
        report.warn(group, 'protocol.linux.url', 'formularly:// handler is registered',
                    'not registered yet; install the .desktop entry with xdg-mime default formularly.desktop x-scheme-handler/formularly')
    mime = ''
    try:
        with tempfile.NamedTemporaryFile('w', suffix='.eqe', delete=False, encoding='utf-8') as handle:
            handle.write('{}')
            sample = handle.name
        try:
            _rc, out = _run_capture(['xdg-mime', 'query', 'filetype', sample])
            mime = out.strip().splitlines()[0].strip() if out.strip() else ''
        finally:
            try:
                os.unlink(sample)
            except OSError:
                pass
    except Exception:
        mime = ''
    eqe_handler = ''
    generic = {'', 'text/plain', 'application/octet-stream', 'application/x-empty'}
    candidates = [mime] if mime not in generic else []
    candidates.append('application/x-formularly-eqe')
    for candidate in candidates:
        _rc, out = _run_capture(['xdg-mime', 'query', 'default', candidate])
        eqe_handler = out.strip().splitlines()[0].strip() if out.strip() else ''
        if eqe_handler:
            mime = candidate
            break
    if eqe_handler:
        eqe_desktop = _find_desktop_file(eqe_handler)
        report.ok(group, 'protocol.linux.eqe', '.eqe file association is registered',
                  '%s -> %s' % (mime, eqe_desktop or eqe_handler))
    else:
        report.warn(group, 'protocol.linux.eqe', '.eqe file association is registered',
                    'not registered yet; %s has no default application' % (mime or 'application/x-formularly-eqe'))


def _run_capture(cmd: list[str]) -> tuple[int, str]:
    import subprocess

    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20,
                              encoding='utf-8', errors='replace')
        return proc.returncode, proc.stdout or ''
    except Exception:
        return 1, ''


# --- orchestration --------------------------------------------------------------


def run_checks(repo: Path, base_url: str, expect_version: str = '', *, use_https: bool = False,
               cert_path: Path | None = None, key_path: Path | None = None,
               live_url: str | None = None, skip_server: bool = False,
               skip_protocol: bool = False, timeout: float = 20.0) -> Report:
    report = Report()
    repo = repo.resolve()
    base_url = base_url.rstrip('/')
    if not expect_version:
        expect_version, _source = _read_version(repo)
    report.check('files', 'repo.root', 'Checkout directory exists', repo.is_dir(), str(repo))
    report.check('files', 'repo.server', 'Server package is present', (repo / 'equation_editor' / 'server.py').is_file(),
                 'equation_editor/server.py')
    report.check('files', 'repo.app', 'Editor page is present', (repo / 'app' / 'index.html').is_file(), 'app/index.html')
    report.check('files', 'repo.office', 'Office add-in directory is present', (repo / 'office').is_dir(), 'office/')

    manifests: list[tuple[str, dict]] = []
    for host, rel in (('Document', WORD_MANIFEST), ('Presentation', POWERPOINT_MANIFEST)):
        manifests.append((host.lower(), validate_manifest(report, repo, rel, host, base_url, expect_version)))
    ids = [item[1].get('id') for item in manifests if item[1].get('id')]
    report.check('manifest', 'manifest.ids.unique', 'Manifest ids are different', len(ids) == len(set(ids)), ', '.join(ids))

    check_taskpane(report, repo, 'word', dict(manifests)['document'])
    check_taskpane(report, repo, 'powerpoint', dict(manifests)['presentation'])

    server = None
    cert_for_check = cert_path
    key_for_check = key_path
    if live_url:
        origin = live_url.rstrip('/')
        cafile = str(cert_path) if cert_path and str(origin).lower().startswith('https://') else None
        check_http_service(report, repo, origin, [('document', dict(manifests)['document']), ('presentation', dict(manifests)['presentation'])],
                           cafile, timeout, expect_version)
        parsed = urllib.parse.urlsplit(origin)
        if parsed.scheme == 'https' and cert_for_check is None:
            der = socket_certificate(parsed.hostname or '127.0.0.1', parsed.port or 443)
            if der is not None:
                cert_for_check = _write_temp_cert(der)
    elif not skip_server:
        try:
            sys.path.insert(0, str(repo))
            import equation_editor.server as server_module
        except Exception as exc:
            report.fail('server', 'server.import', 'Server package imports', str(exc))
        else:
            if use_https:
                if cert_path is None or key_path is None:
                    ensured = office_cert.ensure_cert(office_cert.default_cert_dir())
                    cert_path = Path(ensured['cert'])
                    key_path = Path(ensured['key'])
                cert_for_check, key_for_check = cert_path, key_path
                server_module._ensure_cert = lambda: (str(cert_path), str(key_path))
            try:
                server = server_module.make_server('127.0.0.1', 0, use_https=use_https, quiet=True)
                port = server.server_address[1]
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                scheme = 'https' if use_https else 'http'
                origin = '%s://127.0.0.1:%d' % (scheme, port)
                cafile = str(cert_path) if use_https and cert_path else None
                check_http_service(report, repo, origin, [('document', dict(manifests)['document']), ('presentation', dict(manifests)['presentation'])],
                                   cafile, timeout, expect_version)
            except Exception as exc:
                report.fail('server', 'server.start', 'Local server starts', str(exc))
            finally:
                if server is not None:
                    try:
                        server.shutdown()
                        server.server_close()
                    except Exception:
                        pass
    else:
        report.skip('server', 'server.start', 'Local server starts', 'skipped by --skip-server')

    if cert_for_check is not None or use_https:
        check_certificate(report, cert_for_check, key_for_check,
                          live_url if live_url else None)
    elif not use_https and not live_url:
        cert_dir = office_cert.default_cert_dir()
        default_cert = cert_dir / office_cert.CERT_FILE
        default_key = cert_dir / office_cert.KEY_FILE
        if default_cert.exists():
            check_certificate(report, default_cert, default_key)
        else:
            report.skip('certificate', 'cert.files', 'Development certificate exists',
                        'run: python scripts/office/office_cert.py ensure')

    if skip_protocol:
        report.skip('protocol', 'protocol.skipped', 'System registration checks', 'skipped by --skip-protocol')
    else:
        check_protocol(report)
    return report


def _write_temp_cert(der: bytes) -> Path:
    directory = Path(tempfile.mkdtemp(prefix='formularly-cert-'))
    atexit.register(shutil.rmtree, directory, True)
    target = directory / office_cert.CERT_FILE
    target.write_bytes(der)
    return target


def format_report(report: Report, repo: Path, base_url: str, expect_version: str, verbose: bool = False) -> str:
    lines = []
    lines.append('Formularly Office add-in readiness check')
    lines.append('Platform: %s | Python %s' % (sys.platform, sys.version.split()[0]))
    lines.append('Checkout: %s' % repo)
    lines.append('Manifest origin: %s | Application version: %s' % (base_url, expect_version or 'unknown'))
    lines.append('')
    group_titles = {
        'files': 'Checkout files', 'manifest': 'Manifest cross-checks', 'manifest:document': 'Word manifest',
        'manifest:presentation': 'PowerPoint manifest', 'taskpane:word': 'Word task pane',
        'taskpane:powerpoint': 'PowerPoint task pane', 'server': 'Local service', 'certificate': 'HTTPS certificate',
        'protocol': 'formularly:// and .eqe registration',
    }
    current = None
    for item in report.checks:
        if item['group'] != current:
            current = item['group']
            lines.append('== %s ==' % group_titles.get(current, current))
        marker = {'PASS': '[PASS]', 'FAIL': '[FAIL]', 'WARN': '[WARN]', 'SKIP': '[SKIP]'}[item['status']]
        line = '%s %-44s %s' % (marker, item['title'], item['detail'])
        lines.append(line.rstrip())
    lines.append('')
    counts = report.counts()
    lines.append('Summary: %d passed, %d failed, %d warnings, %d skipped (%d checks)' % (
        counts['pass'], counts['fail'], counts['warn'], counts['skip'], counts['total']))
    failed = [item for item in report.checks if item['status'] == 'FAIL']
    if failed:
        lines.append('')
        lines.append('Failures:')
        for item in failed:
            lines.append('  - [%s] %s: %s' % (item['group'], item['title'], item['detail']))
    warnings = [item for item in report.checks if item['status'] == 'WARN']
    if warnings and verbose:
        lines.append('')
        lines.append('Warnings:')
        for item in warnings:
            lines.append('  - [%s] %s: %s' % (item['group'], item['title'], item['detail']))
    return '\n'.join(lines)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='replace')
    parser = argparse.ArgumentParser(prog='office_doctor.py', description='Check Office add-in readiness on this computer.')
    parser.add_argument('--repo', default=str(REPO_ROOT), help='checkout directory (default: two levels above this script)')
    parser.add_argument('--port', type=int, default=8443, help='port the manifests are expected to use (default: 8443)')
    parser.add_argument('--base-url', default=None, help='origin the manifests must point at (default: https://localhost:<port>)')
    parser.add_argument('--expect-version', default=None, help='version the manifests and server must report')
    parser.add_argument('--https', action='store_true', help='start the local server with HTTPS for the checks')
    parser.add_argument('--cert', default=None, help='certificate PEM for HTTPS checks')
    parser.add_argument('--key', default=None, help='private key PEM for HTTPS checks')
    parser.add_argument('--live', default=None, help='probe a server that is already running at this URL')
    parser.add_argument('--skip-server', action='store_true', help='do not start or probe the local server')
    parser.add_argument('--skip-protocol', action='store_true', help='skip formularly:// and .eqe registration checks')
    parser.add_argument('--timeout', type=float, default=20.0, help='HTTP timeout in seconds')
    parser.add_argument('--strict', action='store_true', help='treat warnings as failures')
    parser.add_argument('--json', action='store_true', help='print a JSON report instead of text')
    parser.add_argument('--verbose', action='store_true', help='list warnings again at the end')
    args = parser.parse_args(argv)
    repo = Path(args.repo).expanduser()
    base_url = (args.base_url or ('https://localhost:%d' % args.port)).rstrip('/')
    expect_version = args.expect_version or _read_version(repo)[0]
    report = run_checks(repo, base_url, expect_version, use_https=args.https,
                        cert_path=Path(args.cert) if args.cert else None,
                        key_path=Path(args.key) if args.key else None,
                        live_url=args.live, skip_server=args.skip_server,
                        skip_protocol=args.skip_protocol, timeout=args.timeout)
    counts = report.counts()
    ok = counts['fail'] == 0 and (not args.strict or counts['warn'] == 0)
    if args.json:
        print(json.dumps({
            'ok': ok, 'platform': sys.platform, 'python': sys.version.split()[0],
            'repo': str(repo.resolve()), 'base_url': base_url, 'expect_version': expect_version,
            'counts': counts, 'checks': report.checks,
        }, indent=2, ensure_ascii=True))
    else:
        print(format_report(report, repo.resolve(), base_url, expect_version, verbose=args.verbose))
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
