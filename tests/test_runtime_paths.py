"""Per-user storage paths, HTTPS certificate placement and read-only install checks."""
from __future__ import annotations

import json
import os
import shutil
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))
from isolation_support import module_isolation  # noqa: E402

setUpModule, tearDownModule = module_isolation("formularly-runtime-paths-test-")

from equation_editor import __version__, paths, server


def _clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith('FORMULARLY_')}
    env.pop('PYTHONUTF8', None)
    env.pop('PYTHONIOENCODING', None)
    if hasattr(os, 'geteuid') and os.geteuid() == 0:
        env['PYTHONDONTWRITEBYTECODE'] = '1'
    env.update(extra)
    return env


def _can_enforce_readonly() -> bool:
    if os.name != 'posix':
        return False
    return not (hasattr(os, 'geteuid') and os.geteuid() == 0)


def _set_readonly(root: Path) -> None:
    if os.name == 'nt':
        for item in [root, *root.rglob('*')]:
            if item.is_file():
                os.chmod(item, stat.S_IREAD)
        return
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        for name in filenames:
            os.chmod(os.path.join(dirpath, name), 0o444)
        for name in dirnames:
            os.chmod(os.path.join(dirpath, name), 0o555)
    os.chmod(root, 0o555)


def _set_writable(root: Path) -> None:
    if not root.exists():
        return
    if os.name == 'nt':
        for item in [root, *root.rglob('*')]:
            if item.is_file():
                os.chmod(item, stat.S_IWRITE | stat.S_IREAD)
        return
    for dirpath, dirnames, filenames in os.walk(root):
        try:
            os.chmod(dirpath, 0o755)
        except OSError:
            pass
        for name in filenames:
            try:
                os.chmod(os.path.join(dirpath, name), 0o644)
            except OSError:
                pass


def _snapshot(root: Path):
    entries = {}
    for item in sorted(root.rglob('*')):
        st = item.lstat()
        entries[item.relative_to(root).as_posix()] = (item.is_dir(), st.st_size, st.st_mtime_ns)
    return entries


def _unverified_context():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _make_openssl_pair(cert: Path, key: Path) -> bool:
    openssl = shutil.which('openssl')
    if not openssl:
        return False
    cert.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [openssl, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
         '-keyout', str(key), '-out', str(cert), '-days', '30',
         '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost,IP:127.0.0.1'],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60,
    )
    return proc.returncode == 0 and cert.is_file() and key.is_file()


DRIVER = """\
import signal
import sys

sys.path.insert(0, sys.argv[1])
from equation_editor.server import make_server


def _stop(signum, frame):
    raise KeyboardInterrupt


signal.signal(signal.SIGTERM, _stop)
if hasattr(signal, 'SIGINT'):
    signal.signal(signal.SIGINT, _stop)

srv = make_server('127.0.0.1', 0, use_https=(sys.argv[2] == '1'), quiet=True)
print(srv.server_address[1], flush=True)
try:
    srv.serve_forever()
except KeyboardInterrupt:
    pass
finally:
    srv.server_close()
"""


class TestUserDirs(unittest.TestCase):
    def test_linux_xdg_defaults(self):
        dirs = paths.user_dirs('linux', env={'TMPDIR': '/tmp'}, home=Path('/home/ada'))
        self.assertEqual(dirs['config'].as_posix(), '/home/ada/.config/formularly')
        self.assertEqual(dirs['data'].as_posix(), '/home/ada/.local/share/formularly')
        self.assertEqual(dirs['cache'].as_posix(), '/home/ada/.cache/formularly')
        self.assertEqual(dirs['log'].as_posix(), '/home/ada/.local/state/formularly')
        self.assertEqual(dirs['tls'].as_posix(), '/home/ada/.local/share/formularly/certificates')
        self.assertEqual(dirs['temp'].as_posix(), '/tmp/formularly')

    def test_linux_xdg_overrides(self):
        env = {
            'XDG_CONFIG_HOME': '/xdg/config',
            'XDG_DATA_HOME': '/xdg/data',
            'XDG_CACHE_HOME': '/xdg/cache',
            'XDG_STATE_HOME': '/xdg/state',
            'TMPDIR': '/xdg/tmp',
        }
        dirs = paths.user_dirs('linux', env=env, home=Path('/home/ada'))
        self.assertEqual(dirs['config'].as_posix(), '/xdg/config/formularly')
        self.assertEqual(dirs['data'].as_posix(), '/xdg/data/formularly')
        self.assertEqual(dirs['cache'].as_posix(), '/xdg/cache/formularly')
        self.assertEqual(dirs['log'].as_posix(), '/xdg/state/formularly')
        self.assertEqual(dirs['tls'].as_posix(), '/xdg/data/formularly/certificates')
        self.assertEqual(dirs['temp'].as_posix(), '/xdg/tmp/formularly')

    def test_linux_xdg_overrides_with_windows_path_flavour(self):
        from pathlib import PureWindowsPath
        env = {
            'XDG_CONFIG_HOME': '/xdg/config',
            'XDG_DATA_HOME': '/xdg/data',
            'XDG_CACHE_HOME': '/xdg/cache',
            'XDG_STATE_HOME': '/xdg/state',
            'TMPDIR': '/xdg/tmp',
        }
        with mock.patch.object(paths, 'Path', PureWindowsPath):
            dirs = paths.user_dirs('linux', env=env, home=PureWindowsPath('/home/ada'))
        self.assertEqual(dirs['config'].as_posix(), '/xdg/config/formularly')
        self.assertEqual(dirs['data'].as_posix(), '/xdg/data/formularly')
        self.assertEqual(dirs['cache'].as_posix(), '/xdg/cache/formularly')
        self.assertEqual(dirs['log'].as_posix(), '/xdg/state/formularly')
        self.assertEqual(dirs['tls'].as_posix(), '/xdg/data/formularly/certificates')
        self.assertEqual(dirs['temp'].as_posix(), '/xdg/tmp/formularly')

    def test_linux_relative_xdg_values_are_ignored(self):
        env = {'XDG_CONFIG_HOME': 'relative/config', 'XDG_DATA_HOME': '', 'TMPDIR': '/tmp'}
        dirs = paths.user_dirs('linux', env=env, home=Path('/home/ada'))
        self.assertEqual(dirs['config'].as_posix(), '/home/ada/.config/formularly')
        self.assertEqual(dirs['data'].as_posix(), '/home/ada/.local/share/formularly')

    def test_macos_defaults(self):
        dirs = paths.user_dirs('darwin', env={'TMPDIR': '/var/folders/xy/T'}, home=Path('/Users/ada'))
        self.assertEqual(dirs['config'].as_posix(), '/Users/ada/Library/Application Support/Formularly')
        self.assertEqual(dirs['data'].as_posix(), '/Users/ada/Library/Application Support/Formularly')
        self.assertEqual(dirs['cache'].as_posix(), '/Users/ada/Library/Caches/Formularly')
        self.assertEqual(dirs['log'].as_posix(), '/Users/ada/Library/Logs/Formularly')
        self.assertEqual(dirs['tls'].as_posix(), '/Users/ada/Library/Application Support/Formularly/certificates')
        self.assertEqual(dirs['temp'].as_posix(), '/var/folders/xy/T/formularly')

    def test_macos_ignores_xdg_variables(self):
        env = {'XDG_CONFIG_HOME': '/xdg/config', 'TMPDIR': '/tmp'}
        dirs = paths.user_dirs('darwin', env=env, home=Path('/Users/ada'))
        self.assertEqual(dirs['config'].as_posix(), '/Users/ada/Library/Application Support/Formularly')

    def test_windows_defaults(self):
        env = {
            'APPDATA': 'C:/Users/Ada/AppData/Roaming',
            'LOCALAPPDATA': 'C:/Users/Ada/AppData/Local',
            'TEMP': 'C:/Users/Ada/AppData/Local/Temp',
            'XDG_CONFIG_HOME': 'C:/xdg/config',
        }
        dirs = paths.user_dirs('win32', env=env, home=Path('C:/Users/Ada'))
        self.assertEqual(dirs['config'].as_posix(), 'C:/Users/Ada/AppData/Roaming/Formularly')
        self.assertEqual(dirs['data'].as_posix(), 'C:/Users/Ada/AppData/Local/Formularly')
        self.assertEqual(dirs['cache'].as_posix(), 'C:/Users/Ada/AppData/Local/Formularly/Cache')
        self.assertEqual(dirs['log'].as_posix(), 'C:/Users/Ada/AppData/Local/Formularly/Logs')
        self.assertEqual(dirs['tls'].as_posix(), 'C:/Users/Ada/AppData/Local/Formularly/certificates')
        self.assertEqual(dirs['temp'].as_posix(), 'C:/Users/Ada/AppData/Local/Temp/Formularly')

    def test_windows_fallbacks_without_environment(self):
        dirs = paths.user_dirs('win32', env={}, home=Path('C:/Users/Ada'))
        self.assertEqual(dirs['config'].as_posix(), 'C:/Users/Ada/AppData/Roaming/Formularly')
        self.assertEqual(dirs['data'].as_posix(), 'C:/Users/Ada/AppData/Local/Formularly')
        self.assertEqual(dirs['temp'].as_posix(), 'C:/Users/Ada/AppData/Local/Temp/Formularly')

    def test_formularly_home_layout(self):
        base = Path('/srv/Formularly State ü')
        dirs = paths.user_dirs('linux', env={'FORMULARLY_HOME': str(base)}, home=Path('/home/ada'))
        self.assertEqual(dirs['config'], base / 'config')
        self.assertEqual(dirs['data'], base / 'data')
        self.assertEqual(dirs['cache'], base / 'cache')
        self.assertEqual(dirs['log'], base / 'logs')
        self.assertEqual(dirs['temp'], base / 'tmp')
        self.assertEqual(dirs['tls'], base / 'data' / 'certificates')

    def test_individual_overrides_win(self):
        base = Path('/srv/Formularly State')
        env = {
            'FORMULARLY_HOME': str(base),
            'FORMULARLY_DATA_DIR': '/srv/data two',
            'FORMULARLY_TLS_DIR': '/srv/private certs',
            'FORMULARLY_TEMP_DIR': '/srv/tmp two',
        }
        dirs = paths.user_dirs('linux', env=env, home=Path('/home/ada'))
        self.assertEqual(dirs['data'], Path('/srv/data two'))
        self.assertEqual(dirs['tls'], Path('/srv/private certs'))
        self.assertEqual(dirs['temp'], Path('/srv/tmp two'))

    def test_tls_follows_data_override(self):
        env = {'FORMULARLY_DATA_DIR': '/srv/data two'}
        dirs = paths.user_dirs('linux', env=env, home=Path('/home/ada'))
        self.assertEqual(dirs['tls'], Path('/srv/data two/certificates'))

    def test_tilde_expansion_uses_supplied_home(self):
        env = {'FORMULARLY_HOME': '~/Formularly State'}
        dirs = paths.user_dirs('linux', env=env, home=Path('/home/ada'))
        self.assertEqual(dirs['config'].as_posix(), '/home/ada/Formularly State/config')

    def test_empty_values_are_ignored(self):
        env = {'FORMULARLY_HOME': '   ', 'FORMULARLY_TLS_DIR': '', 'TMPDIR': '/tmp'}
        dirs = paths.user_dirs('linux', env=env, home=Path('/home/ada'))
        self.assertEqual(dirs['config'].as_posix(), '/home/ada/.config/formularly')
        self.assertEqual(dirs['tls'].as_posix(), '/home/ada/.local/share/formularly/certificates')

    def test_custom_tls_pair(self):
        env = {'FORMULARLY_TLS_CERT': '~/certs/local.pem', 'FORMULARLY_TLS_KEY': '~/certs/local-key.pem'}
        pair = paths.custom_tls_pair(env=env, home=Path('/home/ada'))
        self.assertEqual(pair, (Path('/home/ada/certs/local.pem'), Path('/home/ada/certs/local-key.pem')))
        self.assertIsNone(paths.custom_tls_pair(env={}, home=Path('/home/ada')))
        with self.assertRaises(paths.StorageError) as caught:
            paths.custom_tls_pair(env={'FORMULARLY_TLS_CERT': '/tmp/only-cert.pem'}, home=Path('/home/ada'))
        self.assertIn('FORMULARLY_TLS_KEY', str(caught.exception))

    def test_convenience_functions_do_not_create_directories(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / 'not created yet'
            with mock.patch.dict(os.environ, _clean_env(FORMULARLY_HOME=str(base)), clear=True):
                for func in (paths.config_dir, paths.data_dir, paths.cache_dir,
                             paths.log_dir, paths.temp_dir, paths.tls_dir, paths.tls_pair):
                    func()
            self.assertFalse(base.exists())

    def test_ensure_dir_creates_private_directory(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / 'a' / 'b' / 'state ü'
            result = paths.ensure_dir(target)
            self.assertEqual(result, target)
            self.assertTrue(target.is_dir())
            if os.name == 'posix':
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o700)

    def test_ensure_dir_keeps_existing_permissions(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / 'existing'
            target.mkdir()
            if os.name == 'posix':
                os.chmod(target, 0o755)
            paths.ensure_dir(target, private=True)
            if os.name == 'posix':
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o755)

    def test_ensure_dir_rejects_file(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / 'occupied'
            target.write_text('x', encoding='utf-8')
            with self.assertRaises(paths.StorageError) as caught:
                paths.ensure_dir(target)
            self.assertEqual(caught.exception.path, target)
            self.assertIn('not a directory', str(caught.exception))

    @unittest.skipUnless(_can_enforce_readonly(), 'needs POSIX permissions and a non-root user')
    def test_ensure_dir_reports_unwritable_parent(self):
        with tempfile.TemporaryDirectory() as td:
            parent = Path(td) / 'locked'
            parent.mkdir()
            os.chmod(parent, 0o500)
            try:
                with self.assertRaises(paths.StorageError) as caught:
                    paths.ensure_dir(parent / 'child')
                self.assertIn('FORMULARLY_HOME', str(caught.exception))
            finally:
                os.chmod(parent, 0o700)


class TestLibraryDir(unittest.TestCase):
    def test_library_uses_per_user_data_folder(self):
        from equation_editor.eq_library import store
        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / 'state ü with spaces'
            with mock.patch.dict(os.environ, _clean_env(FORMULARLY_HOME=str(base)), clear=True):
                self.assertEqual(store.default_library_dir(), base / 'data' / 'library')
            custom = base / 'custom library'
            with mock.patch.dict(os.environ, _clean_env(FORMULARLY_LIBRARY_DIR=str(custom)), clear=True):
                self.assertEqual(store.default_library_dir(), custom)


class TestRenderTempDir(unittest.TestCase):
    def test_rasterize_uses_configured_temp_directory(self):
        if not shutil.which('rsvg-convert'):
            self.skipTest('rsvg-convert is not available')
        from equation_editor.eqrender import render
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10" fill="red"/></svg>'
        with tempfile.TemporaryDirectory() as td:
            temp_root = Path(td) / 'render tmp ü'
            with mock.patch.dict(os.environ, _clean_env(FORMULARLY_TEMP_DIR=str(temp_root)), clear=True):
                png = render.rasterize_svg(svg, dpi=72)
            self.assertTrue(png.startswith(b'\x89PNG'))
            self.assertTrue(temp_root.is_dir())
            self.assertEqual(list(temp_root.iterdir()), [])


class TestCertificateStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='formularly-cert-'))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _env(self, **extra):
        patcher = mock.patch.dict(os.environ, _clean_env(**extra), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_generates_pair_under_user_home(self):
        if not shutil.which('openssl'):
            self.skipTest('OpenSSL is not available')
        state = self.tmp / 'Formularly State ü with spaces'
        self._env(FORMULARLY_HOME=str(state))
        cert, key = server._ensure_cert()
        cert_path, key_path = Path(cert), Path(key)
        cert_dir = state / 'data' / 'certificates'
        self.assertEqual(cert_path, cert_dir / paths.TLS_CERT_NAME)
        self.assertEqual(key_path, cert_dir / paths.TLS_KEY_NAME)
        self.assertTrue(cert_path.is_file())
        self.assertTrue(key_path.is_file())
        self.assertTrue(cert_path.read_bytes().startswith(b'-----BEGIN CERTIFICATE-----'))
        self.assertIn(b'PRIVATE KEY', key_path.read_bytes())
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(str(cert_path), str(key_path))
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(key_path.stat().st_mode), 0o600)
        self.assertEqual(sorted(p.name for p in cert_dir.iterdir()),
                         sorted([paths.TLS_CERT_NAME, paths.TLS_KEY_NAME]))

    def test_tls_directory_override_is_used_for_generation(self):
        if not shutil.which('openssl'):
            self.skipTest('OpenSSL is not available')
        state = self.tmp / 'state'
        custom_tls = self.tmp / 'private certs ü'
        self._env(FORMULARLY_HOME=str(state), FORMULARLY_TLS_DIR=str(custom_tls))
        cert, key = server._ensure_cert()
        self.assertEqual(Path(cert), custom_tls / paths.TLS_CERT_NAME)
        self.assertEqual(Path(key), custom_tls / paths.TLS_KEY_NAME)
        self.assertTrue(Path(cert).is_file() and Path(key).is_file())
        self.assertFalse((state / 'data' / 'certificates').exists())

    def test_reuses_existing_pair(self):
        if not shutil.which('openssl'):
            self.skipTest('OpenSSL is not available')
        state = self.tmp / 'state'
        self._env(FORMULARLY_HOME=str(state))
        cert, key = server._ensure_cert()
        cert_bytes = Path(cert).read_bytes()
        key_bytes = Path(key).read_bytes()
        mtime = Path(cert).stat().st_mtime_ns
        again_cert, again_key = server._ensure_cert()
        self.assertEqual((again_cert, again_key), (cert, key))
        self.assertEqual(Path(cert).read_bytes(), cert_bytes)
        self.assertEqual(Path(key).read_bytes(), key_bytes)
        self.assertEqual(Path(cert).stat().st_mtime_ns, mtime)

    def test_regenerates_invalid_pair(self):
        if not shutil.which('openssl'):
            self.skipTest('OpenSSL is not available')
        state = self.tmp / 'state'
        self._env(FORMULARLY_HOME=str(state))
        cert, key = server._ensure_cert()
        Path(cert).write_text('not a certificate\n', encoding='utf-8')
        Path(key).write_text('not a key\n', encoding='utf-8')
        cert2, key2 = server._ensure_cert()
        self.assertEqual((cert2, key2), (cert, key))
        self.assertTrue(Path(cert2).read_bytes().startswith(b'-----BEGIN CERTIFICATE-----'))
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert2, key2)
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(Path(key2).stat().st_mode), 0o600)

    def test_restricts_existing_key_permissions(self):
        if os.name != 'posix' or not shutil.which('openssl'):
            self.skipTest('needs POSIX permissions and OpenSSL')
        state = self.tmp / 'state'
        self._env(FORMULARLY_HOME=str(state))
        cert, key = server._ensure_cert()
        os.chmod(key, 0o644)
        server._ensure_cert()
        self.assertEqual(stat.S_IMODE(Path(key).stat().st_mode), 0o600)

    def test_custom_pair_from_environment(self):
        if not shutil.which('openssl'):
            self.skipTest('OpenSSL is not available')
        first = self.tmp / 'first'
        self._env(FORMULARLY_HOME=str(first))
        cert, key = server._ensure_cert()
        second = self.tmp / 'second'
        patcher = mock.patch.dict(os.environ, _clean_env(
            FORMULARLY_HOME=str(second),
            FORMULARLY_TLS_CERT=cert,
            FORMULARLY_TLS_KEY=key,
        ), clear=True)
        with patcher:
            self.assertEqual(server._ensure_cert(), (cert, key))
        self.assertFalse(second.exists())

    def test_custom_pair_errors_are_clear(self):
        self._env(FORMULARLY_TLS_CERT=str(self.tmp / 'only.pem'))
        with self.assertRaises(paths.StorageError) as caught:
            server._ensure_cert()
        self.assertIn('FORMULARLY_TLS_KEY', str(caught.exception))

        self._env(FORMULARLY_TLS_CERT=str(self.tmp / 'missing.pem'),
                  FORMULARLY_TLS_KEY=str(self.tmp / 'missing-key.pem'))
        with self.assertRaises(RuntimeError) as caught:
            server._ensure_cert()
        message = str(caught.exception)
        self.assertIn('not found', message)
        self.assertIn('FORMULARLY_TLS_CERT', message)

        cert = self.tmp / 'bad.pem'
        key = self.tmp / 'bad-key.pem'
        cert.write_text('bad', encoding='utf-8')
        key.write_text('bad', encoding='utf-8')
        self._env(FORMULARLY_TLS_CERT=str(cert), FORMULARLY_TLS_KEY=str(key))
        with self.assertRaises(RuntimeError) as caught:
            server._ensure_cert()
        self.assertIn('could not be loaded', str(caught.exception))

    def test_missing_openssl_message(self):
        self._env(FORMULARLY_HOME=str(self.tmp / 'state'))
        empty_install = self.tmp / 'install'
        empty_install.mkdir()
        with mock.patch.object(server, 'ROOT', empty_install):
            with mock.patch.object(server.shutil, 'which', return_value=None):
                with self.assertRaises(RuntimeError) as caught:
                    server._ensure_cert()
        message = str(caught.exception)
        self.assertIn('OpenSSL', message)
        self.assertIn('FORMULARLY_TLS_CERT', message)
    @unittest.skipUnless(_can_enforce_readonly(), 'needs POSIX permissions and a non-root user')
    def test_unwritable_state_reports_clear_error(self):
        fake_install = self.tmp / 'install'
        fake_install.mkdir()
        locked = self.tmp / 'locked'
        locked.mkdir()
        os.chmod(locked, 0o500)
        try:
            self._env(FORMULARLY_HOME=str(locked / 'state'))
            with mock.patch.object(server, 'ROOT', fake_install):
                with self.assertRaises(RuntimeError) as caught:
                    server._ensure_cert()
            self.assertIn('FORMULARLY_HOME', str(caught.exception))
        finally:
            os.chmod(locked, 0o700)

    def test_https_server_serves_and_creates_user_certificate(self):
        if not shutil.which('openssl'):
            self.skipTest('OpenSSL is not available')
        state = self.tmp / 'state ü'
        self._env(FORMULARLY_HOME=str(state))
        srv = server.make_server('127.0.0.1', 0, use_https=True, quiet=True)
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        base = f'https://127.0.0.1:{port}'
        ctx = _unverified_context()
        try:
            with urllib.request.urlopen(urllib.request.Request(base + '/api/health', headers={'X-Formularly-Client': 'local'}), timeout=30, context=ctx) as resp:
                health = json.loads(resp.read().decode('utf-8'))
            self.assertTrue(health['ok'])
            self.assertEqual(health['name'], 'Formularly')
            self.assertEqual(health['version'], __version__)

            req = urllib.request.Request(
                base + '/api/tools/call',
                data=json.dumps({'name': 'math:solve_equation',
                                 'arguments': {'latex': 'x^2 - 5x + 6 = 0', 'variable': 'x'}}).encode('utf-8'),
                headers={'Content-Type': 'application/json', 'X-Formularly-Client': 'local'},
            )
            with urllib.request.urlopen(req, timeout=60, context=ctx) as resp:
                payload = json.loads(resp.read().decode('utf-8'))
            self.assertTrue(payload['ok'])
            self.assertEqual(payload['result']['solutions'], ['2', '3'])

            req = urllib.request.Request(
                base + '/api/export/docx',
                data=json.dumps({'title': 'Read only', 'latex': 'a^2 + b^2 = c^2'}).encode('utf-8'),
                headers={'Content-Type': 'application/json', 'X-Formularly-Client': 'local'},
            )
            with urllib.request.urlopen(req, timeout=60, context=ctx) as resp:
                data = resp.read()
            self.assertTrue(data.startswith(b'PK'))
        finally:
            srv.shutdown()
            srv.server_close()
        cert_dir = state / 'data' / 'certificates'
        self.assertEqual(srv.cert_path, str(cert_dir / paths.TLS_CERT_NAME))
        self.assertTrue((cert_dir / paths.TLS_CERT_NAME).is_file())
        self.assertTrue((cert_dir / paths.TLS_KEY_NAME).is_file())
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE((cert_dir / paths.TLS_KEY_NAME).stat().st_mode), 0o600)


def _read_port(proc: subprocess.Popen, timeout: float = 30.0) -> int:
    result = {}

    def read_line():
        try:
            result['line'] = proc.stdout.readline()
        except Exception as exc:  # pragma: no cover - defensive
            result['error'] = exc

    reader = threading.Thread(target=read_line, daemon=True)
    reader.start()
    reader.join(timeout)
    line = result.get('line', '').strip()
    if not line:
        if proc.poll() is None:
            proc.kill()
        try:
            _, stderr = proc.communicate(timeout=10)
        except Exception:
            stderr = ''
        raise AssertionError(f'The server did not announce its port. stderr: {stderr}')
    return int(line)


class TestReadOnlyInstall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix='formularly-ro-'))
        cls.install = cls.tmp / 'Formularly Read Only ü with spaces'
        cls.install.mkdir()
        ignore = shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo')
        for name in ('equation_editor', 'app', 'data', 'office'):
            shutil.copytree(ROOT / name, cls.install / name, ignore=ignore)
        cls.driver = cls.tmp / 'run_server.py'
        cls.driver.write_text(DRIVER, encoding='utf-8')
        _set_readonly(cls.install)
        cls.before = _snapshot(cls.install)

    @classmethod
    def tearDownClass(cls):
        _set_writable(cls.install)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _state(self, name: str) -> Path:
        return self.tmp / (name + ' State ü with spaces')

    def _env(self, state: Path):
        env = _clean_env(FORMULARLY_HOME=str(state))
        existing = env.get('PYTHONPATH')
        env['PYTHONPATH'] = str(self.install) + (os.pathsep + existing if existing else '')
        return env

    def _start(self, state: Path, use_https: bool):
        proc = subprocess.Popen(
            [sys.executable, str(self.driver), str(self.install), '1' if use_https else '0'],
            cwd=str(self.install), env=self._env(state),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8',
        )
        port = _read_port(proc)
        return proc, port

    def _stop(self, proc: subprocess.Popen):
        if proc.poll() is None:
            proc.terminate()
        try:
            _, stderr = proc.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            _, stderr = proc.communicate()
        return proc.returncode, stderr

    def test_install_path_has_spaces_and_non_ascii(self):
        self.assertIn(' ', self.install.name)
        self.assertTrue(any(ord(ch) > 127 for ch in self.install.name))

    def test_selftest_from_read_only_install(self):
        state = self._state('selftest')
        proc = subprocess.run(
            [sys.executable, '-m', 'equation_editor', 'selftest'],
            cwd=str(self.install), env=self._env(state),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
        )
        stdout = proc.stdout.decode('utf-8', errors='replace')
        stderr = proc.stderr.decode('utf-8', errors='replace')
        self.assertEqual(proc.returncode, 0, msg=stderr)
        self.assertIn('10/10 checks passed', stdout)
        self.assertEqual(_snapshot(self.install), self.before)
        self.assertFalse(state.exists())

    def test_selftest_with_legacy_console_encoding(self):
        state = self._state('cp1252')
        env = self._env(state)
        env['PYTHONIOENCODING'] = 'cp1252'
        env.pop('PYTHONUTF8', None)
        proc = subprocess.run(
            [sys.executable, '-m', 'equation_editor', 'selftest'],
            cwd=str(self.install), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
        )
        stderr = proc.stderr.decode('utf-8', errors='replace')
        self.assertEqual(proc.returncode, 0, msg=stderr)
        self.assertIn(b'10/10 checks passed', proc.stdout)
        self.assertNotIn(b'UnicodeEncodeError', proc.stderr)
        self.assertEqual(_snapshot(self.install), self.before)

    def test_http_server_from_read_only_install(self):
        state = self._state('http')
        proc, port = self._start(state, use_https=False)
        base = f'http://127.0.0.1:{port}'
        try:
            with urllib.request.urlopen(urllib.request.Request(base + '/api/health', headers={'X-Formularly-Client': 'local'}), timeout=30) as resp:
                health = json.loads(resp.read().decode('utf-8'))
            self.assertTrue(health['ok'])
            self.assertEqual(health['version'], __version__)

            with urllib.request.urlopen(base + '/', timeout=30) as resp:
                html = resp.read().decode('utf-8', errors='replace')
            self.assertIn('Formularly', html)

            req = urllib.request.Request(
                base + '/api/tools/call',
                data=json.dumps({'name': 'math:solve_equation',
                                 'arguments': {'latex': 'x^2 - 5x + 6 = 0', 'variable': 'x'}}).encode('utf-8'),
                headers={'Content-Type': 'application/json', 'X-Formularly-Client': 'local'},
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                payload = json.loads(resp.read().decode('utf-8'))
            self.assertTrue(payload['ok'])
            self.assertEqual(payload['result']['solutions'], ['2', '3'])

            req = urllib.request.Request(
                base + '/api/export/docx',
                data=json.dumps({'title': 'Read only', 'latex': r'\frac{a}{b}'}).encode('utf-8'),
                headers={'Content-Type': 'application/json', 'X-Formularly-Client': 'local'},
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read()
            self.assertTrue(data.startswith(b'PK'))

            record = {
                'id': 'eq_readonly01',
                'kind': 'display',
                'ast': {'version': 1, 'type': 'math', 'children': [{'type': 'char', 'value': 'x'}]},
                'latex': 'x',
                'title': 'Stored from a read-only install',
                'category': 'Algebra',
                'description': 'Example',
                'tags': ['Algebra'],
            }
            req = urllib.request.Request(
                base + '/api/library/equations',
                data=json.dumps(record, ensure_ascii=False).encode('utf-8'),
                headers={'Content-Type': 'application/json; charset=utf-8', 'X-Formularly-Client': 'local'},
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                self.assertEqual(resp.status, 201)
                created = json.loads(resp.read().decode('utf-8'))
            self.assertTrue(created['ok'])
            self.assertEqual(created['equation']['id'], 'eq_readonly01')
        finally:
            code, stderr = self._stop(proc)
        if os.name == 'posix':
            self.assertEqual(code, 0, msg=stderr)
        self.assertEqual(_snapshot(self.install), self.before)
        library_dir = state / 'data' / 'library'
        self.assertTrue((library_dir / 'library.json').is_file())
        self.assertTrue((library_dir / 'equations' / 'eq_readonly01' / 'meta.json').is_file())

    def test_https_server_from_read_only_install(self):
        if not shutil.which('openssl'):
            self.skipTest('OpenSSL is not available')
        state = self._state('https')
        proc, port = self._start(state, use_https=True)
        base = f'https://127.0.0.1:{port}'
        ctx = _unverified_context()
        try:
            with urllib.request.urlopen(urllib.request.Request(base + '/api/health', headers={'X-Formularly-Client': 'local'}), timeout=30, context=ctx) as resp:
                health = json.loads(resp.read().decode('utf-8'))
            self.assertTrue(health['ok'])
            self.assertEqual(health['version'], __version__)

            req = urllib.request.Request(
                base + '/api/tools/call',
                data=json.dumps({'name': 'math:solve_equation',
                                 'arguments': {'latex': 'x^2 - 5x + 6 = 0', 'variable': 'x'}}).encode('utf-8'),
                headers={'Content-Type': 'application/json', 'X-Formularly-Client': 'local'},
            )
            with urllib.request.urlopen(req, timeout=60, context=ctx) as resp:
                payload = json.loads(resp.read().decode('utf-8'))
            self.assertTrue(payload['ok'])
            self.assertEqual(payload['result']['solutions'], ['2', '3'])
        finally:
            code, stderr = self._stop(proc)
        if os.name == 'posix':
            self.assertEqual(code, 0, msg=stderr)
        cert_dir = state / 'data' / 'certificates'
        self.assertTrue((cert_dir / paths.TLS_CERT_NAME).is_file())
        self.assertTrue((cert_dir / paths.TLS_KEY_NAME).is_file())
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE((cert_dir / paths.TLS_KEY_NAME).stat().st_mode), 0o600)
        self.assertEqual(_snapshot(self.install), self.before)


if __name__ == '__main__':
    unittest.main(verbosity=2)
