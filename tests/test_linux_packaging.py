"""Checks for the Linux packaging scripts and metadata.

The tests stage installs into temporary directories, run the installed native
wrapper without a display, exercise file and link handoff, uninstall cleanup,
and build the Debian package and AppImage layout.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent


def find_repo_root() -> Path:
    for candidate in (HERE.parent, *HERE.parents):
        if (
            (candidate / 'Cargo.toml').is_file()
            and (candidate / 'native' / 'crates' / 'formularly-core' / 'src' / 'lib.rs').is_file()
            and (candidate / 'app' / 'index.html').is_file()
        ):
            return candidate
    raise RuntimeError('cannot find the Formularly checkout above the test file')


REPO = find_repo_root()
PACKAGING = REPO / 'packaging' / 'linux'
IS_LINUX = sys.platform.startswith('linux')
SCRIPTS = [
    'install.sh', 'uninstall.sh', 'build_deb.sh', 'build_appimage.sh', 'build_common.sh',
    'bin/formularly', 'appimage/AppRun', 'deb/postinst', 'deb/postrm',
]
EXECUTABLES = [
    'install.sh', 'uninstall.sh', 'build_deb.sh', 'build_appimage.sh',
    'bin/formularly', 'appimage/AppRun', 'deb/postinst', 'deb/postrm',
]

try:
    from playwright.sync_api import sync_playwright  # type: ignore
except Exception:  # pragma: no cover - optional browser dependency
    sync_playwright = None


def repo_version() -> str:
    source = REPO / 'native' / 'crates' / 'formularly-core' / 'src' / 'lib.rs'
    match = re.search(r'PRODUCT_VERSION:\s*&str\s*=\s*"([^"]+)"', source.read_text(encoding='utf-8'))
    if not match:
        raise RuntimeError('PRODUCT_VERSION is missing from formularly-core')
    return match.group(1)


VERSION = repo_version()


def find_binary() -> Path | None:
    candidates: list[Path] = []
    if os.environ.get('FORMULARLY_BINARY'):
        candidates.append(Path(os.environ['FORMULARLY_BINARY']))
    target_dir = os.environ.get('CARGO_TARGET_DIR')
    if target_dir:
        base = Path(target_dir)
        if not base.is_absolute():
            base = REPO / base
        candidates.append(base / 'release' / 'formularly')
    candidates.extend([
        REPO / 'target' / 'release' / 'formularly',
        REPO / 'native' / 'target' / 'release' / 'formularly',
    ])
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate.resolve()
    return None


def cleanup_env() -> dict[str, str]:
    env = dict(os.environ)
    for key in list(env):
        if key.startswith('FORMULARLY_'):
            del env[key]
    for key in ('PYTHONPATH', 'PYTHONHOME', 'PYTHONUTF8', 'PYTHONIOENCODING', 'XDG_RUNTIME_DIR'):
        env.pop(key, None)
    env['LC_ALL'] = 'C'
    return env


def home_env(home: Path, work: Path, binary: Path | None = None, include_binary: bool = True) -> dict[str, str]:
    env = cleanup_env()
    env.update({
        'HOME': str(home),
        'XDG_DATA_HOME': str(home / '.local' / 'share'),
        'XDG_CONFIG_HOME': str(home / '.config'),
        'XDG_CACHE_HOME': str(home / '.cache'),
        'XDG_STATE_HOME': str(home / '.local' / 'state'),
        'TMPDIR': str(work),
        'PYTHONDONTWRITEBYTECODE': '1',
    })
    if include_binary and binary is not None:
        env['FORMULARLY_BINARY'] = str(binary)
    return env


def bundled_env(home: Path, work: Path) -> dict[str, str]:
    return home_env(home, work, binary=None, include_binary=False)


def system_webkit_runtime_present() -> bool:
    for candidate in (
        '/usr/lib/x86_64-linux-gnu/libwebkit2gtk-4.1.so.0',
        '/usr/lib/aarch64-linux-gnu/libwebkit2gtk-4.1.so.0',
        '/usr/lib64/libwebkit2gtk-4.1.so.0',
        '/usr/lib/libwebkit2gtk-4.1.so.0',
    ):
        if Path(candidate).exists():
            return True
    return False


def run_command(args, env=None, cwd=None, timeout=120):
    return subprocess.run(
        [str(arg) for arg in args],
        env=env,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        encoding='utf-8',
        errors='replace',
    )


def read_first_line(process, timeout=45.0) -> str:
    holder: dict[str, str] = {}

    def reader():
        try:
            holder['line'] = process.stdout.readline()
        except Exception as exc:  # pragma: no cover - defensive
            holder['error'] = str(exc)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        process.kill()
        raise AssertionError('the service did not print its address in time')
    return holder.get('line', '').strip()


def wait_health(base: str, timeout=45.0, https=False):
    opener = urllib.request.build_opener()
    if https:
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl._create_unverified_context()))
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            request = urllib.request.Request(base + '/api/health', headers={'X-Formularly-Client': 'local'})
            with opener.open(request, timeout=2) as response:
                return json.loads(response.read().decode('utf-8'))
        except Exception as exc:
            last_error = exc
            time.sleep(0.15)
    raise AssertionError(f'health check never succeeded for {base}: {last_error}')


def start_server(executable: Path, env: dict[str, str], extra=(), port: int = 0):
    args = [str(executable), 'serve', '--no-window', '--port', str(port), *[str(item) for item in extra]]
    process = subprocess.Popen(
        args,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding='utf-8',
        errors='replace',
    )
    line = read_first_line(process)
    match = re.search(r'https?://\S+', line)
    if not match:
        try:
            process.kill()
            stderr = process.stderr.read() if process.stderr else ''
        finally:
            pass
        raise AssertionError(f'service did not print an address: {line!r} {stderr!r}')
    url = match.group(0)
    parsed = urllib.parse.urlsplit(url)
    base = f'{parsed.scheme}://{parsed.netloc}'
    actual_port = parsed.port or port
    return process, line, url, base, actual_port


def stop_server(process, expect_code=0, timeout=20.0) -> str:
    if process.poll() is None:
        process.send_signal(signal.SIGTERM)
    try:
        code = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)
        raise AssertionError('service did not stop after SIGTERM')
    stderr = process.stderr.read() if process.stderr else ''
    stdout = process.stdout.read() if process.stdout else ''
    for stream in (process.stdout, process.stderr):
        if stream is not None:
            stream.close()
    if expect_code is not None and code != expect_code:
        raise AssertionError(f'service exited with {code}, expected {expect_code}: {stderr}')
    return stderr + stdout


def make_equation_file(directory: Path, name: str = 'linux packaging check.eqe',
                       title: str = 'Linux packaging check',
                       description: str = 'Opened through the desktop launcher') -> Path:
    candidates = sorted((REPO / 'examples').glob('*.eqe'), key=lambda path: (path.name != 'quadratic-formula.eqe', path.name))
    document = None
    for candidate in candidates:
        try:
            data = json.loads(candidate.read_text(encoding='utf-8'))
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get('ast'), dict):
            document = data
            break
    if document is None:
        raise RuntimeError('no equation file with an AST found in examples/')
    document['title'] = title
    document['description'] = description
    target = directory / name
    target.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding='utf-8')
    return target


def scan_clean_tree(root: Path):
    for path in root.rglob('*'):
        names = set(path.relative_to(root).parts)
        assert '__pycache__' not in names, f'bytecode cache shipped: {path}'
        assert 'node_modules' not in names, f'node_modules shipped: {path}'
        assert path.suffix not in ('.pyc', '.pyo'), f'compiled Python shipped: {path}'
        assert path.name != 'formularly_launcher.py', f'legacy launcher shipped: {path}'


def host_debian_arch() -> str:
    machine = os.uname().machine
    return {'x86_64': 'amd64', 'aarch64': 'arm64', 'armv7l': 'armhf', 'i686': 'i386'}.get(machine, machine)


def write_fake_appimagetool_script(path: Path) -> None:
    path.write_text(
        '#!/bin/sh\n'
        'if [ "${1:-}" = "--version" ]; then exit 1; fi\n'
        'if [ "${1:-}" = "--appimage-extract" ]; then\n'
        '  mkdir -p squashfs-root\n'
        "  cat > squashfs-root/AppRun <<'APPLET'\n"
        '#!/bin/sh\n'
        'printf "appimagetool args:" >> "$FAKE_APPIMAGETOOL_LOG"\n'
        'for arg in "$@"; do printf " [%s]" "$arg" >> "$FAKE_APPIMAGETOOL_LOG"; done\n'
        'printf "\\n" >> "$FAKE_APPIMAGETOOL_LOG"\n'
        'out=""\n'
        'for arg in "$@"; do out=$arg; done\n'
        'printf "#!/bin/sh\\nexit 0\\n" > "$out"\n'
        'chmod 755 "$out"\n'
        'APPLET\n'
        '  chmod 755 squashfs-root/AppRun\n'
        '  exit 0\n'
        'fi\n'
        'exit 1\n',
        encoding='utf-8',
    )
    path.chmod(0o755)


def binary_max_glibc_version(binary: Path) -> str | None:
    found: list[str] = []
    if shutil.which('readelf'):
        result = run_command(['readelf', '-V', binary], env=cleanup_env())
        if result.returncode == 0:
            found = re.findall(r'GLIBC_(\d+(?:\.\d+)+)', result.stdout)
    if not found and shutil.which('objdump'):
        result = run_command(['objdump', '-T', binary], env=cleanup_env())
        if result.returncode == 0:
            found = re.findall(r'GLIBC_(\d+(?:\.\d+)+)', result.stdout)
    if not found:
        return None
    return max(found, key=lambda value: tuple(int(part) for part in value.split('.')))


@unittest.skipUnless(IS_LINUX, 'Linux packaging checks run on Linux')
class MetadataTests(unittest.TestCase):
    def test_mime_xml(self):
        path = PACKAGING / 'mime' / 'application-x-formularly-eqe.xml'
        root = ET.parse(path).getroot()
        namespace = '{http://www.freedesktop.org/standards/shared-mime-info}'
        self.assertEqual(root.tag, namespace + 'mime-info')
        mime = root.find(namespace + 'mime-type')
        self.assertIsNotNone(mime)
        self.assertEqual(mime.get('type'), 'application/x-formularly-eqe')
        globs = [node.get('pattern') for node in mime.findall(namespace + 'glob')]
        self.assertIn('*.eqe', globs)
        subclass = mime.find(namespace + 'sub-class-of')
        self.assertIsNotNone(subclass)
        self.assertEqual(subclass.get('type'), 'application/json')
        comment = mime.find(namespace + 'comment')
        self.assertTrue(comment is not None and (comment.text or '').strip())

    def test_desktop_template(self):
        text = (PACKAGING / 'formularly.desktop.in').read_text(encoding='utf-8')
        self.assertNotIn('\r', text)
        entries = dict(line.split('=', 1) for line in text.splitlines() if '=' in line and not line.startswith('['))
        self.assertEqual(entries['Type'], 'Application')
        self.assertEqual(entries['Name'], 'Formularly')
        self.assertEqual(entries['Icon'], 'formularly')
        self.assertEqual(entries['Terminal'], 'false')
        self.assertEqual(entries['Exec'], '@EXEC@ open %u')
        mime_types = set(entries['MimeType'].split(';')) - {''}
        self.assertEqual(mime_types, {'application/x-formularly-eqe', 'x-scheme-handler/formularly'})
        categories = set(entries['Categories'].split(';')) - {''}
        self.assertIn('Education', categories)
        self.assertIn('Math', categories)

    def test_appimage_desktop_entry(self):
        text = (PACKAGING / 'formularly-appimage.desktop').read_text(encoding='utf-8')
        self.assertIn('Exec=formularly open %u', text)
        self.assertIn('x-scheme-handler/formularly', text)
        self.assertEqual(text, (PACKAGING / 'formularly.desktop.in').read_text(encoding='utf-8').replace('@EXEC@', 'formularly'))

    def test_metainfo_validation(self):
        template = (PACKAGING / 'org.formularly.Formularly.metainfo.xml.in').read_text(encoding='utf-8')
        self.assertNotIn('\r', template)
        with tempfile.TemporaryDirectory() as tmp:
            rendered = Path(tmp) / 'org.formularly.Formularly.metainfo.xml'
            script = (
                'set -eu\n'
                f'. {shlex.quote(str(PACKAGING / "build_common.sh"))}\n'
                f'render_metainfo {shlex.quote(str(PACKAGING / "org.formularly.Formularly.metainfo.xml.in"))} '
                f'{shlex.quote(str(rendered))} {shlex.quote(VERSION)}\n'
            )
            result = run_command(['sh', '-c', script])
            self.assertEqual(result.returncode, 0, result.stderr)
            root = ET.parse(rendered).getroot()
            self.assertEqual(root.get('type'), 'desktop-application')
            self.assertEqual(root.findtext('id'), 'org.formularly.Formularly')
            self.assertEqual(root.findtext('metadata_license'), 'CC0-1.0')
            self.assertEqual(root.findtext('project_license'), 'MIT')
            self.assertEqual(root.findtext('launchable'), 'formularly.desktop')
            self.assertEqual(root.findtext('provides/binary'), 'formularly')
            releases = [node.get('version') for node in root.findall('releases/release')]
            self.assertIn(VERSION, releases)
            if shutil.which('appstreamcli'):
                result = run_command(['appstreamcli', 'validate', '--no-net', '--explain', rendered], env=cleanup_env())
                output = result.stdout + result.stderr
                self.assertEqual(result.returncode, 0, output)
                self.assertIn('Validation was successful', output)
            else:  # pragma: no cover - optional host tool
                self.skipTest('appstreamcli is not installed')

    def test_man_page(self):
        text = (PACKAGING / 'formularly.1').read_text(encoding='utf-8')
        self.assertNotIn('\r', text)
        self.assertTrue(text.startswith('.TH FORMULARLY 1'))
        self.assertNotRegex(text.lower(), r'\bpython[0-9.]*\b')
        self.assertIn('@VERSION@', text)
        plain = text.replace('\\-', '-')
        for option in (
            '--version', '--help', '--host', '--port', '--https', '--open', '--no-browser', '--no-window',
            '--new-instance', '--mcp-port', '--app-dir', '--repo', '--state-dir', '--quiet', '--selftest',
            '--format', '--latex', '--input', '--out', '--word-equations', '--anchor', '--prefix', '--user',
            '--system', '--mode', '--origin', '--no-start', '--print-url', '--json',
        ):
            self.assertIn(option, plain, option)
        for command in ('serve', 'export', 'convert', 'inspect', 'validate', 'selftest', 'mcp', 'open',
                        'office', 'examples', 'install', 'uninstall', 'version'):
            self.assertIn(command, plain)
        self.assertIn('formularly://edit?file=', text)
        self.assertIn('application/x-formularly-eqe', plain)
        with tempfile.TemporaryDirectory() as tmp:
            rendered = Path(tmp) / 'formularly.1'
            script = (
                'set -eu\n'
                f'. {shlex.quote(str(PACKAGING / "build_common.sh"))}\n'
                f'render_manpage {shlex.quote(str(PACKAGING / "formularly.1"))} {shlex.quote(str(rendered))} {shlex.quote(VERSION)}\n'
            )
            result = run_command(['sh', '-c', script])
            self.assertEqual(result.returncode, 0, result.stderr)
            rendered_text = rendered.read_text(encoding='utf-8')
            self.assertIn(f'Formularly {VERSION}', rendered_text)
            self.assertNotIn('@VERSION@', rendered_text)
            if shutil.which('groff'):
                result = run_command(['groff', '-man', '-z', '-ww', rendered], env=cleanup_env())
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr.strip(), '')
            else:  # pragma: no cover - optional host tool
                self.skipTest('groff is not installed')

    def test_icons(self):
        for size in (16, 24, 32, 48, 64, 128, 256, 512):
            for kind, name in (('apps', 'formularly.png'), ('mimetypes', 'application-x-formularly-eqe.png')):
                path = PACKAGING / 'hicolor' / f'{size}x{size}' / kind / name
                self.assertTrue(path.is_file(), path)
                data = path.read_bytes()
                self.assertEqual(data[:8], b'\x89PNG\r\n\x1a\n')
                width, height = struct.unpack('>II', data[16:24])
                self.assertEqual((width, height), (size, size))

    def test_scripts_parse_and_are_python_free(self):
        for relative in SCRIPTS:
            path = PACKAGING / relative
            self.assertTrue(path.is_file(), path)
            data = path.read_bytes()
            self.assertNotIn(b'\r\n', data, f'CRLF line endings in {relative}')
            result = run_command(['sh', '-n', path], env=cleanup_env())
            self.assertEqual(result.returncode, 0, f'{relative}: {result.stderr}')
            text = data.decode('utf-8')
            self.assertNotRegex(text.lower(), r'\bpython[0-9.]*\b', f'{relative} mentions Python')
        self.assertFalse((PACKAGING / 'formularly_launcher.py').exists(), 'legacy launcher still present')
        for relative in EXECUTABLES:
            self.assertTrue(os.access(PACKAGING / relative, os.X_OK), f'{relative} is not executable')

    def test_build_common_helpers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = (
                'set -eu\n'
                f'. {shlex.quote(str(PACKAGING / "build_common.sh"))}\n'
                f'printf "version=%s\\n" "$(product_version {shlex.quote(str(REPO))})"\n'
                'printf "plain=%s\\n" "$(desktop_escape /usr/bin/formularly)"\n'
                'printf "spaced=%s\\n" "$(desktop_escape "/home/with space/bin/formularly")"\n'
                f'render_desktop {shlex.quote(str(PACKAGING / "formularly.desktop.in"))} {shlex.quote(str(root / "formularly.desktop"))} "/home/with space/bin/formularly"\n'
                f'render_control {shlex.quote(str(PACKAGING / "deb" / "control.in"))} {shlex.quote(str(root / "control"))} 1.2.3.4 amd64 1234 2.39\n'
                'printf "control=%s\\n" "$(grep -c "@[A-Z0-9_]*@" ' + shlex.quote(str(root / 'control')) + ' || true)"\n'
            )
            result = run_command(['sh', '-c', script], env=cleanup_env())
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(f'version={VERSION}', result.stdout)
            self.assertIn('plain=/usr/bin/formularly', result.stdout)
            self.assertIn('spaced="/home/with space/bin/formularly"', result.stdout)
            self.assertTrue(result.stdout.rstrip().endswith('control=0'))
            desktop = (root / 'formularly.desktop').read_text(encoding='utf-8')
            self.assertIn('Exec="/home/with space/bin/formularly" open %u', desktop)
            control = (root / 'control').read_text(encoding='utf-8')
            self.assertIn('Version: 1.2.3.4', control)
            self.assertIn('Architecture: amd64', control)
            self.assertIn('Installed-Size: 1234', control)
            self.assertIn('Depends: libc6 (>= 2.39), libgcc-s1', control)

    def test_resolve_binary_uses_release_builds_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / 'repo'
            debug = repo / 'target' / 'debug' / 'formularly'
            debug.parent.mkdir(parents=True)
            debug.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
            debug.chmod(0o755)
            release = repo / 'target' / 'release' / 'formularly'
            release.parent.mkdir(parents=True)
            release.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
            release.chmod(0o755)
            env = cleanup_env()
            env.pop('CARGO_TARGET_DIR', None)
            script = (
                'set -eu\n'
                f'. {shlex.quote(str(PACKAGING / "build_common.sh"))}\n'
                f'if value=$(resolve_binary {shlex.quote(str(repo))} ""); then printf "found=%s\\n" "$value"; else printf "none\\n"; fi\n'
            )
            result = run_command(['sh', '-c', script], env=env)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(str(release), result.stdout)
            release.unlink()
            result = run_command(['sh', '-c', script], env=env)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.strip(), 'none')

    def test_validate_elf_binary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            elf64 = root / 'elf64'
            header = bytearray(64)
            header[0:4] = b'\x7fELF'
            header[4] = 2
            header[5] = 1
            struct.pack_into('<H', header, 18, 62)
            elf64.write_bytes(bytes(header))
            arm64 = root / 'arm64'
            header_arm = bytearray(header)
            struct.pack_into('<H', header_arm, 18, 183)
            arm64.write_bytes(bytes(header_arm))
            text = root / 'text'
            text.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
            windows = root / 'formularly.exe'
            windows.write_bytes(b'MZ' + b'\x00' * 62)

            def check(binary, expected):
                script = (
                    'set -eu\n'
                    f'. {shlex.quote(str(PACKAGING / "build_common.sh"))}\n'
                    f'validate_elf_binary {shlex.quote(str(binary))} {shlex.quote(expected)} check\n'
                )
                return run_command(['sh', '-c', script], env=cleanup_env())

            ok = check(elf64, 'amd64')
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            ok = check(elf64, 'x86_64')
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            ok = check(arm64, 'arm64')
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            wrong = check(elf64, 'arm64')
            self.assertNotEqual(wrong.returncode, 0)
            self.assertIn('ELF machine 62', wrong.stderr)
            self.assertIn('aarch64', wrong.stderr)
            script = check(text, 'amd64')
            self.assertNotEqual(script.returncode, 0)
            self.assertIn('not a Linux ELF executable', script.stderr)
            script = check(windows, 'amd64')
            self.assertNotEqual(script.returncode, 0)
            self.assertIn('Windows executable', script.stderr)

    def test_required_glibc_version(self):
        binary = find_binary()
        if binary is None:
            self.skipTest('native formularly executable has not been built')
        if not (shutil.which('readelf') or shutil.which('objdump')):
            self.skipTest('readelf and objdump are not installed')
        script = (
            'set -eu\n'
            f'. {shlex.quote(str(PACKAGING / "build_common.sh"))}\n'
            f'required_glibc_version {shlex.quote(str(binary))} check\n'
        )
        result = run_command(['sh', '-c', script], env=cleanup_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        version = result.stdout.strip()
        self.assertRegex(version, r'^\d+(?:\.\d+)+$')
        expected = binary_max_glibc_version(binary)
        if expected:
            self.assertEqual(version, expected)

    def test_build_scripts_refuse_non_elf_and_wrong_arch_binaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            text = root / 'formularly'
            text.write_text('#!/bin/sh\nexit 0\n', encoding='utf-8')
            text.chmod(0o755)
            out = root / 'out'
            out.mkdir()
            env = cleanup_env()
            env['TMPDIR'] = str(root)
            deb = run_command([
                PACKAGING / 'build_deb.sh', '--output-dir', out, '--binary', text, '--quiet',
            ], env=env, cwd=REPO, timeout=120)
            self.assertNotEqual(deb.returncode, 0)
            self.assertIn('not a Linux ELF executable', deb.stderr)
            image = run_command([
                PACKAGING / 'build_appimage.sh', '--output-dir', out, '--binary', text, '--quiet',
            ], env=env, cwd=REPO, timeout=120)
            self.assertNotEqual(image.returncode, 0)
            self.assertIn('not a Linux ELF executable', image.stderr)

            elf = root / 'formularly-elf'
            header = bytearray(64)
            header[0:4] = b'\x7fELF'
            header[4] = 2
            header[5] = 1
            struct.pack_into('<H', header, 18, 62)
            elf.write_bytes(bytes(header))
            elf.chmod(0o755)
            wrong_deb = run_command([
                PACKAGING / 'build_deb.sh', '--output-dir', out, '--binary', elf, '--arch', 'arm64', '--quiet',
            ], env=env, cwd=REPO, timeout=120)
            self.assertNotEqual(wrong_deb.returncode, 0)
            self.assertIn('ELF machine 62', wrong_deb.stderr)
            wrong_image = run_command([
                PACKAGING / 'build_appimage.sh', '--output-dir', out, '--binary', elf, '--arch', 'aarch64', '--quiet',
            ], env=env, cwd=REPO, timeout=120)
            self.assertNotEqual(wrong_image.returncode, 0)
            self.assertIn('ELF machine 62', wrong_image.stderr)
            install_env = cleanup_env()
            install_env.update({'HOME': str(root / 'home'), 'XDG_DATA_HOME': str(root / 'home' / '.local' / 'share')})
            installed = run_command([
                PACKAGING / 'install.sh', '--destdir', root / 'stage', '--no-register', '--quiet', '--binary', text,
            ], env=install_env, cwd=REPO, timeout=120)
            self.assertNotEqual(installed.returncode, 0)
            self.assertIn('not a Linux ELF executable', installed.stderr)
            self.assertFalse((root / 'stage').exists())


@unittest.skipUnless(IS_LINUX, 'Linux packaging checks run on Linux')
class InstallTests(unittest.TestCase):
    def setUp(self):
        binary = find_binary()
        if binary is None:
            self.skipTest('native formularly executable has not been built')
        self.binary = binary
        self.tmpdir = Path(tempfile.mkdtemp(prefix='formularly-linux-check-'))
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)
        self.home = self.tmpdir / 'home with space'
        self.home.mkdir(parents=True)
        self.env = home_env(self.home, self.tmpdir, self.binary)
        self.prefix = self.home / '.local'
        self.data = self.home / '.local' / 'share'

    def install(self, *extra, env=None):
        result = run_command([PACKAGING / 'install.sh', '--quiet', *extra], env=env or self.env, cwd=REPO)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def test_install_layout_and_uninstall(self):
        self.install()
        launcher = self.prefix / 'bin' / 'formularly'
        self.assertTrue(launcher.is_file())
        self.assertTrue(os.access(launcher, os.X_OK))
        wrapper_text = launcher.read_text(encoding='utf-8')
        self.assertIn('FORMULARLY_ROOT', wrapper_text)
        self.assertIn('exec', wrapper_text)
        app_dest = self.prefix / 'lib' / 'formularly'
        for relative in (
            'formularly', 'app/index.html', 'app/js/app.js', 'data/constants.json',
            'office/word-addin/manifest.xml', 'examples/quadratic-formula.eqe',
            'LICENSE', 'README.md', 'THIRD_PARTY_NOTICES.md',
        ):
            self.assertTrue((app_dest / relative).is_file(), relative)
        self.assertTrue(os.access(app_dest / 'formularly', os.X_OK))
        self.assertFalse((app_dest / 'formularly_launcher.py').exists())
        self.assertFalse((app_dest / 'equation_editor').exists())
        self.assertEqual(list(app_dest.rglob('*.py')), [])
        scan_clean_tree(app_dest)

        desktop = (self.data / 'applications' / 'formularly.desktop').read_text(encoding='utf-8')
        self.assertIn(f'Exec="{self.prefix}/bin/formularly" open %u', desktop)
        self.assertIn('MimeType=application/x-formularly-eqe;x-scheme-handler/formularly;', desktop)
        mime_xml = self.data / 'mime' / 'packages' / 'formularly.xml'
        self.assertIn('application/x-formularly-eqe', mime_xml.read_text(encoding='utf-8'))
        metainfo = (self.data / 'metainfo' / 'org.formularly.Formularly.metainfo.xml').read_text(encoding='utf-8')
        self.assertIn(f'<release version="{VERSION}"', metainfo)
        man = (self.data / 'man' / 'man1' / 'formularly.1').read_text(encoding='utf-8')
        self.assertIn(f'Formularly {VERSION}', man)
        self.assertTrue((self.data / 'doc' / 'formularly' / 'LICENSE').is_file())
        self.assertTrue((self.data / 'doc' / 'formularly' / 'THIRD_PARTY_NOTICES.md').is_file())
        for size in (16, 24, 32, 48, 64, 128, 256, 512):
            self.assertTrue((self.data / 'icons' / 'hicolor' / f'{size}x{size}' / 'apps' / 'formularly.png').is_file())
            self.assertTrue((self.data / 'icons' / 'hicolor' / f'{size}x{size}' / 'mimetypes' / 'application-x-formularly-eqe.png').is_file())

        mimeapps = self.home / '.config' / 'mimeapps.list'
        self.assertTrue(mimeapps.is_file())
        text = mimeapps.read_text(encoding='utf-8')
        self.assertIn('application/x-formularly-eqe=formularly.desktop', text)
        self.assertIn('x-scheme-handler/formularly=formularly.desktop', text)
        if shutil.which('xdg-mime') and ' ' not in str(self.home):
            for mime in ('application/x-formularly-eqe', 'x-scheme-handler/formularly'):
                query = run_command(['xdg-mime', 'query', 'default', mime], env=self.env)
                self.assertEqual(query.stdout.strip(), 'formularly.desktop', query.stderr)

        version_run = run_command([launcher, '--version'], env=self.env, cwd=self.tmpdir)
        self.assertEqual(version_run.returncode, 0, version_run.stderr)
        self.assertEqual(version_run.stdout.strip(), f'Formularly {VERSION}')
        self.assertNotIn('python', version_run.stdout.lower())

        selftest = run_command([launcher, 'selftest'], env=self.env, cwd=self.tmpdir, timeout=120)
        self.assertEqual(selftest.returncode, 0, selftest.stdout + selftest.stderr)
        self.assertRegex(selftest.stdout, r'(\d+)/\1 checks passed')
        self.assertIn(f'product version is {VERSION}', selftest.stdout)

        other_bin = self.prefix / 'bin' / 'unrelated-program'
        other_bin.write_text('#!/bin/sh\n', encoding='utf-8')
        other_desktop = self.data / 'applications' / 'unrelated.desktop'
        other_desktop.write_text('[Desktop Entry]\nType=Application\nName=Unrelated\nExec=true\n', encoding='utf-8')
        text = mimeapps.read_text(encoding='utf-8') + 'text/plain=unrelated.desktop;\n'
        mimeapps.write_text(text, encoding='utf-8')
        marker = self.home / '.config' / 'formularly' / 'preferences.json'
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text('{}\n', encoding='utf-8')

        removed = run_command([PACKAGING / 'uninstall.sh', '--quiet', '--purge'], env=self.env, cwd=REPO)
        self.assertEqual(removed.returncode, 0, removed.stdout + removed.stderr)
        self.assertFalse(launcher.exists())
        self.assertFalse(app_dest.exists())
        self.assertFalse((self.data / 'applications' / 'formularly.desktop').exists())
        self.assertFalse((self.data / 'mime' / 'packages' / 'formularly.xml').exists())
        self.assertFalse((self.data / 'metainfo' / 'org.formularly.Formularly.metainfo.xml').exists())
        self.assertFalse((self.data / 'man' / 'man1' / 'formularly.1').exists())
        self.assertFalse((self.data / 'icons' / 'hicolor' / '512x512' / 'apps' / 'formularly.png').exists())
        self.assertFalse((self.data / 'icons' / 'hicolor' / '512x512' / 'mimetypes' / 'application-x-formularly-eqe.png').exists())
        self.assertFalse((self.data / 'doc' / 'formularly').exists())
        self.assertTrue(other_bin.exists())
        self.assertTrue(other_desktop.exists())
        self.assertFalse(marker.exists())
        remaining = mimeapps.read_text(encoding='utf-8') if mimeapps.exists() else ''
        self.assertNotIn('formularly.desktop', remaining)
        self.assertIn('text/plain=unrelated.desktop', remaining)
        again = run_command([PACKAGING / 'uninstall.sh', '--quiet'], env=self.env, cwd=REPO)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)

    def test_wrapper_sets_root_and_execs_bundled_binary(self):
        prefix = self.tmpdir / 'prefix'
        bin_dir = prefix / 'bin'
        app_root = prefix / 'lib' / 'formularly'
        bin_dir.mkdir(parents=True)
        (app_root / 'app').mkdir(parents=True)
        (app_root / 'app' / 'index.html').write_text('<!doctype html>\n', encoding='utf-8')
        stub = app_root / 'formularly'
        stub.write_text(
            '#!/bin/sh\n'
            'printf "root=%s\\n" "${FORMULARLY_ROOT:-}"\n'
            'printf "args=%s\\n" "$*"\n',
            encoding='utf-8',
        )
        stub.chmod(0o755)
        wrapper = bin_dir / 'formularly'
        shutil.copy2(PACKAGING / 'bin' / 'formularly', wrapper)
        wrapper.chmod(0o755)
        result = run_command([wrapper, '--version', 'two words'], env=bundled_env(self.home, self.tmpdir), cwd=self.tmpdir)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [f'root={app_root}', 'args=--version two words'])

    def test_xdg_mime_defaults_with_plain_home(self):
        if not shutil.which('xdg-mime'):
            self.skipTest('xdg-mime is not installed')
        home = self.tmpdir / 'plain-home'
        home.mkdir()
        env = home_env(home, self.tmpdir, self.binary)
        result = run_command([PACKAGING / 'install.sh', '--quiet'], env=env, cwd=REPO)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for mime in ('application/x-formularly-eqe', 'x-scheme-handler/formularly'):
            query = run_command(['xdg-mime', 'query', 'default', mime], env=env)
            self.assertEqual(query.stdout.strip(), 'formularly.desktop', query.stderr)
        sample = self.tmpdir / 'sample.eqe'
        sample.write_text('{"format": "equation-editor", "version": 1, "ast": {"type": "math", "children": []}}', encoding='utf-8')
        detected = run_command(['xdg-mime', 'query', 'filetype', sample], env=env)
        self.assertEqual(detected.stdout.strip(), 'application/x-formularly-eqe', detected.stderr)
        desktop = (home / '.local' / 'share' / 'applications' / 'formularly.desktop').read_text(encoding='utf-8')
        self.assertIn(f'Exec={home}/.local/bin/formularly open %u', desktop)
        self.assertIn('MimeType=application/x-formularly-eqe;x-scheme-handler/formularly;', desktop)

    def test_desktop_handoff_command(self):
        self.install()
        launcher = self.prefix / 'bin' / 'formularly'
        equation = make_equation_file(self.tmpdir, name='handoff check.eqe', title='Handoff check',
                                      description='Delivered through the local handoff API')
        process, line, url, base, port = start_server(launcher, self.env)
        state_file = self.home / '.local' / 'state' / 'formularly' / 'runtime' / 'instance.json'
        try:
            self.assertTrue(state_file.is_file())
            self.assertEqual(state_file.stat().st_mode & 0o777, 0o600)
            state = json.loads(state_file.read_text(encoding='utf-8'))
            self.assertEqual(state['port'], port)
            self.assertEqual(state['format'], 'formularly-instance-v1')
            self.assertTrue(state['token'])
            self.assertEqual(state['version'], VERSION)

            opened = run_command([launcher, 'open', equation, '--mode', 'window', '--origin', 'desktop',
                                  '--print-url', '--no-browser', '--json'], env=self.env, cwd=self.tmpdir, timeout=45)
            self.assertEqual(opened.returncode, 0, opened.stdout + opened.stderr)
            result = json.loads(opened.stdout)
            self.assertTrue(result['ok'])
            self.assertEqual(result['mode'], 'window')
            self.assertEqual(result['instance']['port'], port)
            self.assertIn('?handoff=', result['url'])
            request_id = result['request_id']
            self.assertRegex(request_id, r'^[0-9a-f]{32}$')
            with urllib.request.urlopen(base + f'/api/handoff/requests/{request_id}/document', timeout=5) as response:
                document = json.loads(response.read())
            self.assertEqual(document['name'], equation.name)
            self.assertEqual(document['mode'], 'window')
            self.assertEqual(document['origin'], 'desktop')
            self.assertEqual(document['title'], equation.stem)
            self.assertIn('ast', json.loads(document['text']))
            self.assertEqual(document['sha256'], hashlib.sha256(equation.read_bytes()).hexdigest())

            link = ('formularly://edit?file=' + urllib.parse.quote(str(equation))
                    + '&mode=window&origin=desktop&title=Handoff%20check')
            linked = run_command([launcher, 'open', link, '--print-url', '--no-browser', '--json'],
                                 env=self.env, cwd=self.tmpdir, timeout=45)
            self.assertEqual(linked.returncode, 0, linked.stdout + linked.stderr)
            linked_result = json.loads(linked.stdout)
            self.assertTrue(linked_result['ok'])
            self.assertIn('?handoff=', linked_result['url'])
            with urllib.request.urlopen(base + f"/api/handoff/requests/{linked_result['request_id']}/document", timeout=5) as response:
                linked_document = json.loads(response.read())
            self.assertEqual(linked_document['title'], 'Handoff check')
            self.assertEqual(linked_document['mode'], 'window')
            self.assertEqual(linked_document['origin'], 'desktop')

            invalid = run_command([launcher, 'open', str(self.tmpdir / 'not-there.eqe'), '--json'],
                                  env=self.env, cwd=self.tmpdir, timeout=45)
            self.assertEqual(invalid.returncode, 2, invalid.stdout + invalid.stderr)
            self.assertIn('file not found', invalid.stderr)
        finally:
            stop_server(process)
        self.assertFalse(state_file.exists())

    def test_launcher_file_handoff_and_existing_instance(self):
        self.install()
        launcher = self.prefix / 'bin' / 'formularly'
        equation = make_equation_file(self.tmpdir)
        not_running = run_command([launcher, 'open', equation, '--no-start', '--json'], env=self.env, cwd=self.tmpdir)
        self.assertEqual(not_running.returncode, 3, not_running.stdout + not_running.stderr)
        self.assertIn('not running', not_running.stderr.lower())

        process, line, url, base, port = start_server(launcher, self.env)
        try:
            health = wait_health(base)
            self.assertTrue(health['ok'])
            self.assertEqual(health['name'], 'Formularly')
            self.assertEqual(health['version'], VERSION)

            opened = run_command([launcher, 'open', equation, '--print-url', '--no-browser', '--json'],
                                 env=self.env, cwd=self.tmpdir, timeout=45)
            self.assertEqual(opened.returncode, 0, opened.stdout + opened.stderr)
            opened_result = json.loads(opened.stdout)
            self.assertIn('?handoff=', opened_result['url'])
            with urllib.request.urlopen(base + f"/api/handoff/requests/{opened_result['request_id']}/document", timeout=5) as response:
                document = json.loads(response.read())
            self.assertEqual(document['name'], equation.name)
            self.assertEqual(document['mode'], 'panel')

            second = run_command([launcher, 'serve', '--no-window'], env=self.env, cwd=self.tmpdir, timeout=45)
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            self.assertIn('already running at', second.stdout)
            self.assertIn(base, second.stdout)

            link = 'formularly://edit?file=' + urllib.parse.quote(str(equation)) + '&mode=window'
            linked = run_command([launcher, 'open', link, '--print-url', '--no-browser', '--json'],
                                 env=self.env, cwd=self.tmpdir, timeout=45)
            self.assertEqual(linked.returncode, 0, linked.stdout + linked.stderr)
            linked_result = json.loads(linked.stdout)
            self.assertTrue(linked_result['ok'])
            self.assertEqual(linked_result['mode'], 'window')
            with urllib.request.urlopen(base + f"/api/handoff/requests/{linked_result['request_id']}/document", timeout=5) as response:
                self.assertEqual(json.loads(response.read())['mode'], 'window')

            data_link = 'formularly://edit?data=x%5E2%2B1&name=link.tex&mode=window'
            data_result = run_command([launcher, 'open', data_link, '--print-url', '--no-browser', '--json'],
                                      env=self.env, cwd=self.tmpdir, timeout=45)
            self.assertEqual(data_result.returncode, 0, data_result.stdout + data_result.stderr)
            data_json = json.loads(data_result.stdout)
            with urllib.request.urlopen(base + f"/api/handoff/requests/{data_json['request_id']}/document", timeout=5) as response:
                data_document = json.loads(response.read())
            self.assertTrue(data_document['name'].endswith('-link.tex'), data_document['name'])
            self.assertEqual(data_document['text'], 'x^2+1')
        finally:
            stop_server(process)

        with self.assertRaises(Exception):
            urllib.request.urlopen(urllib.request.Request(base + '/api/health', headers={'X-Formularly-Client': 'local'}), timeout=1)

    def test_launcher_errors_and_https(self):
        self.install()
        launcher = self.prefix / 'bin' / 'formularly'
        missing = run_command([launcher, 'open', str(self.tmpdir / 'missing.eqe')], env=self.env, cwd=self.tmpdir)
        self.assertEqual(missing.returncode, 2)
        self.assertIn('file not found', missing.stderr)
        unsupported = run_command([launcher, 'open', 'https://example.com/equation'], env=self.env, cwd=self.tmpdir)
        self.assertEqual(unsupported.returncode, 2)
        self.assertIn('file not found', unsupported.stderr)
        bad_link = run_command([launcher, 'open', 'formularly://unknown?file=x'], env=self.env, cwd=self.tmpdir)
        self.assertEqual(bad_link.returncode, 2)
        self.assertIn('unknown action', bad_link.stderr)

        equation = make_equation_file(self.tmpdir)
        not_running = run_command([launcher, 'open', equation, '--no-start', '--json'], env=self.env, cwd=self.tmpdir)
        self.assertEqual(not_running.returncode, 3, not_running.stdout + not_running.stderr)

        process, line, url, base, port = start_server(launcher, self.env, extra=('--https',))
        try:
            self.assertTrue(url.startswith('https://'))
            health = wait_health(base, https=True)
            self.assertTrue(health['ok'])
            certs = self.home / '.local' / 'share' / 'formularly' / 'certificates'
            self.assertTrue((certs / 'localhost-cert.pem').is_file())
            self.assertTrue((certs / 'localhost-key.pem').is_file())
            if shutil.which('openssl'):
                info = run_command(['openssl', 'x509', '-in', certs / 'localhost-cert.pem', '-noout', '-subject', '-ext', 'subjectAltName'], env=cleanup_env())
                self.assertEqual(info.returncode, 0, info.stderr)
                self.assertIn('subject=', info.stdout)
                self.assertIn('DNS:localhost', info.stdout)
                self.assertIn('127.0.0.1', info.stdout)
        finally:
            stop_server(process)

    def test_destdir_install_has_no_registration_side_effects(self):
        stage = self.tmpdir / 'stage'
        result = run_command([PACKAGING / 'install.sh', '--prefix', '/usr', '--destdir', stage, '--quiet', '--binary', self.binary], env=self.env, cwd=REPO)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((stage / 'usr' / 'bin' / 'formularly').is_file())
        self.assertTrue((stage / 'usr' / 'lib' / 'formularly' / 'formularly').is_file())
        self.assertTrue((stage / 'usr' / 'lib' / 'formularly' / 'app' / 'index.html').is_file())
        self.assertTrue((stage / 'usr' / 'lib' / 'formularly' / 'examples' / 'quadratic-formula.eqe').is_file())
        self.assertTrue((stage / 'usr' / 'lib' / 'formularly' / 'LICENSE').is_file())
        self.assertTrue((stage / 'usr' / 'share' / 'applications' / 'formularly.desktop').is_file())
        self.assertIn('Exec=/usr/bin/formularly open %u', (stage / 'usr' / 'share' / 'applications' / 'formularly.desktop').read_text(encoding='utf-8'))
        self.assertFalse((self.home / '.config' / 'mimeapps.list').exists())
        self.assertFalse((self.data / 'applications').exists())
        removed = run_command([PACKAGING / 'uninstall.sh', '--prefix', '/usr', '--destdir', stage, '--quiet'], env=self.env, cwd=REPO)
        self.assertEqual(removed.returncode, 0, removed.stdout + removed.stderr)
        self.assertFalse((stage / 'usr' / 'bin' / 'formularly').exists())
        self.assertFalse((stage / 'usr' / 'lib' / 'formularly').exists())

    def test_install_and_run_never_invoke_python(self):
        fake_bin = self.tmpdir / 'fake-bin'
        fake_bin.mkdir()
        log = self.tmpdir / 'python-invocations.log'
        for name in ('python', 'python3'):
            tool = fake_bin / name
            tool.write_text(f'#!/bin/sh\necho "{name}" >> {shlex.quote(str(log))}\nexit 99\n', encoding='utf-8')
            tool.chmod(0o755)
        env = dict(self.env)
        env['PATH'] = str(fake_bin) + os.pathsep + env.get('PATH', '')
        prefix = self.tmpdir / 'python-free-prefix'
        result = run_command([PACKAGING / 'install.sh', '--quiet', '--no-register', '--prefix', prefix], env=env, cwd=REPO)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        launcher = prefix / 'bin' / 'formularly'
        version_run = run_command([launcher, '--version'], env=env, cwd=self.tmpdir)
        self.assertEqual(version_run.returncode, 0, version_run.stderr)
        self.assertEqual(version_run.stdout.strip(), f'Formularly {VERSION}')
        selftest = run_command([launcher, 'selftest'], env=env, cwd=self.tmpdir, timeout=120)
        self.assertEqual(selftest.returncode, 0, selftest.stdout + selftest.stderr)
        self.assertFalse(log.exists(), f'refused Python substitute was called: {log.read_text() if log.exists() else ""}')

    def test_launcher_opens_equation_in_browser(self):
        if sync_playwright is None:
            self.skipTest('playwright is not installed')
        self.install()
        launcher = self.prefix / 'bin' / 'formularly'
        equation = make_equation_file(self.tmpdir)
        process, line, url, base, port = start_server(launcher, self.env)
        try:
            opened = run_command([launcher, 'open', equation, '--mode', 'window', '--origin', 'desktop',
                                  '--print-url', '--no-browser', '--json'], env=self.env, cwd=self.tmpdir, timeout=45)
            self.assertEqual(opened.returncode, 0, opened.stdout + opened.stderr)
            window_url = json.loads(opened.stdout)['url']
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(headless=True)
                    page = browser.new_page()
                    page.goto(window_url, wait_until='load', timeout=40000)
                    page.wait_for_function(
                        "document.querySelector('#alt-text') && document.querySelector('#alt-text').value !== ''",
                        timeout=30000,
                    )
                    self.assertEqual(page.input_value('#doc-title'), 'Linux packaging check')
                    self.assertEqual(page.input_value('#alt-text'), 'Opened through the desktop launcher')
                    self.assertGreaterEqual(page.locator('#equation-editor svg').count(), 1)
                    page.close()
                    browser.close()
            except Exception as exc:
                message = str(exc)
                if 'Executable doesn' in message or 'playwright install' in message:
                    self.skipTest('a Chromium browser for playwright is not installed')
                raise
        finally:
            stop_server(process)


@unittest.skipUnless(IS_LINUX, 'Linux packaging checks run on Linux')
class DebPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('dpkg-deb'):
            raise unittest.SkipTest('dpkg-deb is not installed')
        binary = find_binary()
        if binary is None:
            raise unittest.SkipTest('native formularly executable has not been built')
        cls.binary = binary
        cls.libc_version = binary_max_glibc_version(binary)
        cls.tmpdir = Path(tempfile.mkdtemp(prefix='formularly-deb-check-'))
        cls.output = cls.tmpdir / 'out'
        cls.output.mkdir()
        env = cleanup_env()
        env['TMPDIR'] = str(cls.tmpdir)
        build = run_command([PACKAGING / 'build_deb.sh', '--output-dir', cls.output, '--quiet', '--binary', binary],
                            env=env, cwd=REPO, timeout=300)
        if build.returncode != 0:
            raise AssertionError(f'deb build failed: {build.stdout}\n{build.stderr}')
        cls.arch = host_debian_arch()
        cls.deb = cls.output / f'formularly_{VERSION}_{cls.arch}.deb'
        if not cls.deb.is_file():
            candidates = list(cls.output.glob('*.deb'))
            if not candidates:
                raise AssertionError(f'package was not created in {cls.output}')
            cls.deb = candidates[0]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def test_control_fields(self):
        result = run_command(['dpkg-deb', '--field', self.deb], env=cleanup_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        fields = {}
        current = None
        for line in result.stdout.splitlines():
            if line[:1] in (' ', '\t') and current:
                fields[current] += '\n' + line.strip()
            elif ':' in line:
                key, value = line.split(':', 1)
                current = key.strip()
                fields[current] = value.strip()
        self.assertEqual(fields['Package'], 'formularly')
        self.assertEqual(fields['Version'], VERSION)
        self.assertEqual(fields['Architecture'], self.arch)
        self.assertEqual(fields['Section'], 'science')
        self.assertIn('libc6', fields['Depends'])
        if self.libc_version:
            self.assertIn(f'libc6 (>= {self.libc_version})', fields['Depends'])
        self.assertIn('libgcc-s1', fields['Depends'])
        self.assertIn('libwebkit2gtk-4.1-0', fields['Depends'])
        self.assertIn('libgtk-3-0t64 | libgtk-3-0', fields['Depends'])
        self.assertNotIn('python', fields['Depends'].lower())
        self.assertNotIn('python', fields['Recommends'].lower())
        self.assertNotRegex(fields['Recommends'].lower(), r'chromium|chrome|firefox|browser')
        self.assertGreater(int(fields['Installed-Size']), 1000)
        self.assertIn('Formularly Contributors', fields['Maintainer'])
        self.assertIn('equation editor', fields['Description'].lower())

    def test_contents_and_md5sums(self):
        listing = run_command(['dpkg-deb', '--contents', self.deb], env=cleanup_env())
        self.assertEqual(listing.returncode, 0, listing.stderr)
        lines = listing.stdout.splitlines()
        paths = {line.split()[-1].lstrip('./') for line in lines if line.strip()}
        required = {
            'usr/bin/formularly',
            'usr/lib/formularly/formularly',
            'usr/lib/formularly/formularly-window',
            'usr/lib/formularly/app/index.html',
            'usr/lib/formularly/data/constants.json',
            'usr/lib/formularly/office/word-addin/manifest.xml',
            'usr/lib/formularly/examples/quadratic-formula.eqe',
            'usr/lib/formularly/LICENSE',
            'usr/lib/formularly/README.md',
            'usr/lib/formularly/THIRD_PARTY_NOTICES.md',
            'usr/share/applications/formularly.desktop',
            'usr/share/mime/packages/formularly.xml',
            'usr/share/metainfo/org.formularly.Formularly.metainfo.xml',
            'usr/share/man/man1/formularly.1.gz',
            'usr/share/icons/hicolor/512x512/apps/formularly.png',
            'usr/share/doc/formularly/copyright',
            'usr/share/doc/formularly/changelog.Debian.gz',
        }
        self.assertTrue(required.issubset(paths), sorted(required - paths))
        for path in paths:
            for forbidden in ('__pycache__', '.pyc', 'node_modules', '.git'):
                self.assertNotIn(forbidden, path)
            self.assertFalse(path.endswith('.py'), path)
            self.assertNotIn('formularly_launcher.py', path)
            self.assertNotIn('equation_editor', path)
        executable_line = next(line for line in lines if line.endswith(' ./usr/bin/formularly'))
        self.assertRegex(executable_line, r'^-rwxr-xr-x')
        binary_line = next(line for line in lines if line.endswith(' ./usr/lib/formularly/formularly'))
        self.assertRegex(binary_line, r'^-rwxr-xr-x')
        window_line = next(line for line in lines if line.endswith(' ./usr/lib/formularly/formularly-window'))
        self.assertRegex(window_line, r'^-rwxr-xr-x')

        control_dir = self.tmpdir / 'control'
        if control_dir.exists():
            shutil.rmtree(control_dir)
        extract_control = run_command(['dpkg-deb', '-e', self.deb, control_dir], env=cleanup_env())
        self.assertEqual(extract_control.returncode, 0, extract_control.stderr)
        control_text = (control_dir / 'control').read_text(encoding='utf-8')
        self.assertNotIn('python', control_text.lower())
        md5sums = (control_dir / 'md5sums').read_text(encoding='utf-8').splitlines()
        self.assertGreater(len(md5sums), 200)
        tree = self.tmpdir / 'tree'
        if tree.exists():
            shutil.rmtree(tree)
        extract = run_command(['dpkg-deb', '-x', self.deb, tree], env=cleanup_env())
        self.assertEqual(extract.returncode, 0, extract.stderr)
        checked = 0
        for line in md5sums:
            digest, relative = line.split(None, 1)
            file_path = tree / relative.strip()
            self.assertTrue(file_path.is_file(), relative)
            checked += 1
            self.assertEqual(hashlib.md5(file_path.read_bytes()).hexdigest(), digest, relative)
        self.assertEqual(checked, len(md5sums))
        self.assertEqual(list(tree.rglob('*.py')), [])
        desktop_text = (tree / 'usr/share/applications/formularly.desktop').read_text(encoding='utf-8')
        self.assertIn('Exec=/usr/bin/formularly open %u', desktop_text)
        self.assertIn('application/x-formularly-eqe', desktop_text)
        self.assertIn('x-scheme-handler/formularly', desktop_text)
        self.assertIn(f'<release version="{VERSION}"', (tree / 'usr/share/metainfo/org.formularly.Formularly.metainfo.xml').read_text(encoding='utf-8'))
        copyright_text = (tree / 'usr/share/doc/formularly/copyright').read_text(encoding='utf-8')
        self.assertIn('License: MIT', copyright_text)
        self.assertIn('Copyright:', copyright_text)
        for script in ('postinst', 'postrm'):
            self.assertTrue(os.access(control_dir / script, os.X_OK), script)
            syntax = run_command(['sh', '-n', control_dir / script], env=cleanup_env())
            self.assertEqual(syntax.returncode, 0, f'{script}: {syntax.stderr}')
        scan_clean_tree(tree)

    def test_extracted_package_runs_and_serves(self):
        tree = self.tmpdir / 'run-tree'
        if tree.exists():
            shutil.rmtree(tree)
        extract = run_command(['dpkg-deb', '-x', self.deb, tree], env=cleanup_env())
        self.assertEqual(extract.returncode, 0, extract.stderr)
        if shutil.which('appstreamcli'):
            validation = run_command(['appstreamcli', 'validate-tree', '--no-net', tree], env=cleanup_env())
            output = validation.stdout + validation.stderr
            self.assertEqual(validation.returncode, 0, output)
            self.assertIn('Validation was successful', output)
        home = self.tmpdir / 'deb-home'
        home.mkdir(exist_ok=True)
        env = bundled_env(home, self.tmpdir)
        launcher = tree / 'usr' / 'bin' / 'formularly'
        version_run = run_command([launcher, '--version'], env=env, cwd=self.tmpdir)
        self.assertEqual(version_run.returncode, 0, version_run.stderr)
        self.assertEqual(version_run.stdout.strip(), f'Formularly {VERSION}')
        selftest = run_command([launcher, 'selftest'], env=env, cwd=self.tmpdir, timeout=120)
        self.assertEqual(selftest.returncode, 0, selftest.stdout + selftest.stderr)
        self.assertRegex(selftest.stdout, r'(\d+)/\1 checks passed')
        process, line, url, base, port = start_server(launcher, env)
        try:
            health = wait_health(base)
            self.assertTrue(health['ok'])
            self.assertEqual(health['version'], VERSION)
        finally:
            stop_server(process)


@unittest.skipUnless(IS_LINUX, 'Linux packaging checks run on Linux')
class AppImageStageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        binary = find_binary()
        if binary is None:
            raise unittest.SkipTest('native formularly executable has not been built')
        cls.binary = binary
        cls.tmpdir = Path(tempfile.mkdtemp(prefix='formularly-appimage-stage-'))
        cls.output = cls.tmpdir / 'out'
        cls.output.mkdir()
        cls.log = cls.tmpdir / 'appimagetool.log'
        cls.tool = cls.tmpdir / 'appimagetool'
        cls.tool.write_text(
            '#!/bin/sh\n'
            'if [ "${1:-}" = "--version" ]; then\n'
            '  echo "appimagetool stub 1.0"\n'
            '  exit 0\n'
            'fi\n'
            f'printf "args:" >> {shlex.quote(str(cls.log))}\n'
            'for arg in "$@"; do\n'
            f'  printf " [%s]" "$arg" >> {shlex.quote(str(cls.log))}\n'
            'done\n'
            f'printf "\\n" >> {shlex.quote(str(cls.log))}\n'
            'out=""\n'
            'for arg in "$@"; do out=$arg; done\n'
            'printf "#!/bin/sh\\nexit 0\\n" > "$out"\n'
            'chmod 755 "$out"\n',
            encoding='utf-8',
        )
        cls.tool.chmod(0o755)
        env = cleanup_env()
        env['TMPDIR'] = str(cls.tmpdir)
        env['FORMULARLY_BUILD_CACHE'] = str(cls.tmpdir / 'cache')
        env['FAKE_APPIMAGETOOL_LOG'] = str(cls.log)
        build = run_command([
            PACKAGING / 'build_appimage.sh', '--output-dir', cls.output,
            '--appimagetool', cls.tool, '--binary', binary, '--keep-stage', '--quiet',
        ], env=env, cwd=REPO, timeout=300)
        if build.returncode != 0:
            raise AssertionError(f'AppImage build failed: {build.stdout}\n{build.stderr}')
        lines = [line for line in build.stdout.splitlines() if line.startswith('AppDir: ')]
        if not lines:
            raise AssertionError(f'AppImage build did not print the stage path: {build.stdout!r} {build.stderr!r}')
        cls.appdir = Path(lines[-1].split(': ', 1)[1])
        cls.image = cls.output / f'Formularly-{VERSION}-{os.uname().machine}.AppImage'
        if not cls.image.is_file():
            candidates = list(cls.output.glob('*.AppImage'))
            if not candidates:
                raise AssertionError(f'AppImage was not created in {cls.output}')
            cls.image = candidates[0]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmpdir, ignore_errors=True)
        shutil.rmtree(cls.appdir.parent, ignore_errors=True)

    def test_stage_layout_and_tool_arguments(self):
        root = self.appdir
        self.assertTrue(os.access(root / 'AppRun', os.X_OK))
        self.assertTrue((root / 'formularly.desktop').is_file())
        self.assertTrue((root / 'formularly.png').is_file())
        self.assertTrue((root / '.DirIcon').is_file())
        self.assertTrue((root / 'usr' / 'bin' / 'formularly').is_file())
        self.assertTrue(os.access(root / 'usr' / 'bin' / 'formularly', os.X_OK))
        binary = root / 'usr' / 'lib' / 'formularly' / 'formularly'
        self.assertTrue(binary.is_file())
        self.assertTrue(os.access(binary, os.X_OK))
        window = root / 'usr' / 'lib' / 'formularly' / 'formularly-window'
        self.assertTrue(window.is_file())
        self.assertTrue(os.access(window, os.X_OK))
        for relative in (
            'usr/lib/formularly/app/index.html',
            'usr/lib/formularly/data/constants.json',
            'usr/lib/formularly/office/word-addin/manifest.xml',
            'usr/lib/formularly/examples/quadratic-formula.eqe',
            'usr/lib/formularly/LICENSE',
            'usr/lib/formularly/README.md',
            'usr/lib/formularly/THIRD_PARTY_NOTICES.md',
            'usr/share/applications/formularly.desktop',
            'usr/share/metainfo/org.formularly.Formularly.metainfo.xml',
            'usr/share/man/man1/formularly.1',
        ):
            self.assertTrue((root / relative).is_file(), relative)
        self.assertFalse((root / 'usr' / 'lib' / 'python').exists())
        self.assertFalse((root / 'usr' / 'lib' / 'formularly' / 'vendor').exists())
        self.assertEqual(list(root.rglob('*.py')), [])
        scan_clean_tree(root)
        root_desktop = (root / 'formularly.desktop').read_text(encoding='utf-8')
        self.assertIn('Exec=formularly open %u', root_desktop)
        self.assertIn('x-scheme-handler/formularly', root_desktop)
        installed_desktop = (root / 'usr' / 'share' / 'applications' / 'formularly.desktop').read_text(encoding='utf-8')
        self.assertIn('Exec=formularly open %u', installed_desktop)
        self.assertIn(f'<release version="{VERSION}"', (root / 'usr' / 'share' / 'metainfo' / 'org.formularly.Formularly.metainfo.xml').read_text(encoding='utf-8'))
        if shutil.which('appstreamcli'):
            validation = run_command(['appstreamcli', 'validate-tree', '--no-net', root], env=cleanup_env())
            output = validation.stdout + validation.stderr
            self.assertEqual(validation.returncode, 0, output)
            self.assertIn('Validation was successful', output)
        log = self.log.read_text(encoding='utf-8')
        self.assertIn('--no-appstream', log)
        self.assertIn('--comp', log)
        self.assertIn('zstd', log)
        self.assertIn(str(root), log)
        self.assertIn(str(self.image), log)

    def test_stage_executable_runs_and_serves(self):
        root = self.appdir
        home = self.tmpdir / 'appimage-home'
        home.mkdir(exist_ok=True)
        env = bundled_env(home, self.tmpdir)
        version_run = run_command([root / 'AppRun', '--version'], env=env, cwd=self.tmpdir)
        launcher = root / 'AppRun'
        if not system_webkit_runtime_present():
            self.assertNotEqual(version_run.returncode, 0)
            self.assertIn('libwebkit2gtk-4.1-0', version_run.stdout + version_run.stderr)
            launcher = root / 'usr' / 'bin' / 'formularly'
            version_run = run_command([launcher, '--version'], env=env, cwd=self.tmpdir)
        self.assertEqual(version_run.returncode, 0, version_run.stderr)
        self.assertEqual(version_run.stdout.strip(), f'Formularly {VERSION}')
        selftest = run_command([launcher, 'selftest'], env=env, cwd=self.tmpdir, timeout=120)
        self.assertEqual(selftest.returncode, 0, selftest.stdout + selftest.stderr)
        self.assertRegex(selftest.stdout, r'(\d+)/\1 checks passed')
        process, line, url, base, port = start_server(launcher, env)
        try:
            health = wait_health(base)
            self.assertTrue(health['ok'])
            self.assertEqual(health['version'], VERSION)
        finally:
            stop_server(process)

    def test_first_build_with_empty_cache_downloads_and_runs_appimagetool(self):
        with tempfile.TemporaryDirectory(prefix='formularly-appimage-download-') as name:
            tmp = Path(name)
            fakebin = tmp / 'bin'
            fakebin.mkdir()
            written = tmp / 'appimagetool.AppImage'
            write_fake_appimagetool_script(written)
            curl = fakebin / 'curl'
            curl.write_text(
                '#!/bin/sh\n'
                'out=""\n'
                'while [ $# -gt 0 ]; do\n'
                '  case $1 in\n'
                '    -o) out=$2; shift 2 ;;\n'
                '    *) shift ;;\n'
                '  esac\n'
                'done\n'
                f'cp -f {shlex.quote(str(written))} "$out"\n',
                encoding='utf-8',
            )
            curl.chmod(0o755)
            log = tmp / 'tool.log'
            output = tmp / 'out'
            output.mkdir()
            env = cleanup_env()
            env['PATH'] = str(fakebin) + os.pathsep + env.get('PATH', '')
            env['TMPDIR'] = str(tmp)
            env['FORMULARLY_BUILD_CACHE'] = str(tmp / 'cache')
            env['FAKE_APPIMAGETOOL_LOG'] = str(log)
            build = run_command([
                PACKAGING / 'build_appimage.sh', '--output-dir', output,
                '--binary', self.binary,
            ], env=env, cwd=tmp, timeout=300)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            image = output / f'Formularly-{VERSION}-{os.uname().machine}.AppImage'
            self.assertTrue(image.is_file(), sorted(output.iterdir()))
            self.assertIn('Downloading appimagetool', build.stderr)
            args = log.read_text(encoding='utf-8')
            self.assertIn('--no-appstream', args)
            self.assertIn('--comp', args)
            self.assertIn('zstd', args)
            self.assertIn(str(image), args)

    def test_relative_appimagetool_path_is_resolved_before_extraction(self):
        with tempfile.TemporaryDirectory(prefix='formularly-appimage-relative-') as name:
            tmp = Path(name)
            relative = tmp / 'tools'
            relative.mkdir()
            tool = relative / 'appimagetool.AppImage'
            write_fake_appimagetool_script(tool)
            log = tmp / 'tool.log'
            output = tmp / 'out'
            output.mkdir()
            env = cleanup_env()
            env['TMPDIR'] = str(tmp)
            env['FORMULARLY_BUILD_CACHE'] = str(tmp / 'cache')
            env['FAKE_APPIMAGETOOL_LOG'] = str(log)
            build = run_command([
                PACKAGING / 'build_appimage.sh', '--output-dir', output,
                '--binary', self.binary, '--appimagetool', str(tool.relative_to(tmp)),
                '--quiet',
            ], env=env, cwd=tmp, timeout=300)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            image = output / f'Formularly-{VERSION}-{os.uname().machine}.AppImage'
            self.assertTrue(image.is_file(), sorted(output.iterdir()))
            self.assertIn(str(image), log.read_text(encoding='utf-8'))


def appimage_test_enabled() -> bool:
    if os.environ.get('FORMULARLY_TEST_APPIMAGE', '').lower() in ('1', 'true', 'yes', 'on'):
        return True
    if os.environ.get('APPIMAGETOOL'):
        return True
    return bool(shutil.which('appimagetool'))


@unittest.skipUnless(appimage_test_enabled(), 'set FORMULARLY_TEST_APPIMAGE=1 or APPIMAGETOOL to run the AppImage check')
@unittest.skipUnless(IS_LINUX, 'Linux packaging checks run on Linux')
class AppImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        binary = find_binary()
        if binary is None:
            raise unittest.SkipTest('native formularly executable has not been built')
        cls.tmpdir = Path(tempfile.mkdtemp(prefix='formularly-appimage-check-'))
        cls.output = cls.tmpdir / 'out'
        cls.output.mkdir()
        env = cleanup_env()
        env['TMPDIR'] = str(cls.tmpdir)
        build = run_command([PACKAGING / 'build_appimage.sh', '--output-dir', cls.output, '--binary', binary, '--quiet'],
                            env=env, cwd=REPO, timeout=900)
        if build.returncode != 0:
            raise AssertionError(f'AppImage build failed: {build.stdout}\n{build.stderr}')
        cls.image = next(cls.output.glob('*.AppImage'))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def test_extracted_bundle_is_self_contained(self):
        extract_dir = self.tmpdir / 'run-extract'
        extract_dir.mkdir(exist_ok=True)
        result = run_command([self.image, '--appimage-extract'], env=cleanup_env(), cwd=extract_dir, timeout=180)
        self.assertEqual(result.returncode, 0, result.stderr)
        root = extract_dir / 'squashfs-root'
        self.assertTrue(os.access(root / 'AppRun', os.X_OK))
        self.assertTrue((root / 'usr' / 'lib' / 'formularly' / 'formularly').is_file())
        self.assertTrue((root / 'usr' / 'lib' / 'formularly' / 'formularly-window').is_file())
        self.assertTrue((root / 'usr' / 'lib' / 'formularly' / 'app' / 'index.html').is_file())
        self.assertFalse((root / 'usr' / 'lib' / 'python').exists())
        self.assertEqual(list(root.rglob('*.py')), [])
        scan_clean_tree(root)
        home = self.tmpdir / 'appimage-home'
        home.mkdir(exist_ok=True)
        env = bundled_env(home, self.tmpdir)
        launcher = root / 'AppRun'
        version_run = run_command([launcher, '--version'], env=env, cwd=self.tmpdir)
        if not system_webkit_runtime_present():
            self.assertNotEqual(version_run.returncode, 0)
            self.assertIn('libwebkit2gtk-4.1-0', version_run.stdout + version_run.stderr)
            launcher = root / 'usr' / 'bin' / 'formularly'
            version_run = run_command([launcher, '--version'], env=env, cwd=self.tmpdir)
        self.assertEqual(version_run.returncode, 0, version_run.stderr)
        self.assertEqual(version_run.stdout.strip(), f'Formularly {VERSION}')
        process, line, url, base, port = start_server(launcher, env)
        try:
            health = wait_health(base)
            self.assertTrue(health['ok'])
            self.assertEqual(health['version'], VERSION)
        finally:
            stop_server(process)

    def test_direct_execution_without_fuse(self):
        home = self.tmpdir / 'fuse-home'
        home.mkdir(exist_ok=True)
        env = bundled_env(home, self.tmpdir)
        env['APPIMAGE_EXTRACT_AND_RUN'] = '1'
        result = run_command([self.image, '--version'], env=env, cwd=self.tmpdir, timeout=180)
        if system_webkit_runtime_present():
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout.strip(), f'Formularly {VERSION}')
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('libwebkit2gtk-4.1-0', result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
