#!/usr/bin/env python3
"""Checks for the Office add-in setup helpers (docs/TEST-PLAN-WORD-POWERPOINT.md).

These tests run without Word or PowerPoint: they validate the manifests, start
the local server over HTTP and HTTPS, exercise the certificate helper, run the
sideload scripts against temporary folders and inspect the readiness report.
Run from the checkout root:

    python -m unittest tests.test_office_tooling -v
"""
from __future__ import annotations

import importlib.util
import json
import re
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
import urllib.request
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve()
REPO = Path(os.environ.get('FORMULARLY_REPO', HERE.parent.parent)).resolve()
_TESTS_DIR = HERE.parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))
from isolation_support import module_isolation  # noqa: E402

setUpModule, tearDownModule = module_isolation("formularly-office-tooling-test-")
OFFICE_DIR = REPO / 'scripts' / 'office'
DOCTOR_PATH = OFFICE_DIR / 'office_doctor.py'
CERT_PATH = OFFICE_DIR / 'office_cert.py'
SIDELOAD_SH = OFFICE_DIR / 'sideload.sh'
SIDELOAD_PS1 = OFFICE_DIR / 'sideload.ps1'
CHECK_PS1 = OFFICE_DIR / 'office_check.ps1'
CATALOG_PS1 = OFFICE_DIR / 'catalog.ps1'


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


doctor = _load('office_doctor_under_test', DOCTOR_PATH)
cert_tool = _load('office_cert_under_test', CERT_PATH)


def _temp_dir(prefix: str) -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))


def _run(args: list[str], **kwargs) -> subprocess.CompletedProcess:
    options = {
        'cwd': str(REPO),
        'stdout': subprocess.PIPE,
        'stderr': subprocess.PIPE,
        'timeout': 180,
    }
    options.update(kwargs)
    return subprocess.run(args, **options)


class CertificateToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = _temp_dir('office-cert-')
        cls.py_dir = cls.work / 'python'
        cls.py_info = cert_tool.ensure_cert(cls.py_dir, backend='python')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_python_backend_creates_valid_certificate(self):
        info = self.py_info
        self.assertTrue(info['generated'])
        self.assertEqual(info['backend'], 'python')
        for key in ('cert', 'key', 'der'):
            self.assertTrue(Path(info[key]).is_file(), key)
        self.assertEqual(info['dns_names'], ['localhost'])
        self.assertIn('127.0.0.1', info['ip_addresses'])
        self.assertFalse(info['ca'])
        self.assertTrue(info['basic_constraints'])
        self.assertTrue(info['basic_constraints_critical'])
        self.assertEqual(info['key_usage'], ['digitalSignature', 'keyEncipherment'])
        self.assertTrue(info['key_usage_critical'])
        self.assertEqual(info['extended_key_usage'], ['serverAuth'])
        self.assertTrue(info['server_auth'])
        self.assertTrue(cert_tool.certificate_profile(info)[0])
        self.assertGreaterEqual(info['key_bits'], 2048)
        self.assertGreater(info['days_left'], 300)
        checks = cert_tool.verify_cert(Path(info['cert']), Path(info['key']))
        failed = [item for item in checks if not item['ok']]
        self.assertEqual(failed, [])
        names = {item['name'] for item in checks}
        self.assertIn('TLS handshake for localhost', names)
        self.assertIn('TLS handshake for 127.0.0.1', names)
        self.assertIn('TLS rejects another hostname', names)

    def test_read_cert_info_reports_hashes_and_dates(self):
        info = cert_tool.read_cert_info(Path(self.py_info['cert']))
        self.assertEqual(len(info['sha1']), 40)
        self.assertEqual(len(info['sha256']), 64)
        self.assertGreater(info['not_after'], info['not_before'])
        self.assertGreater(info['days_left'], 0)
        der = Path(self.py_info['der']).read_bytes()
        self.assertEqual(der, info['der'])

    def test_ensure_reuses_valid_pair_and_force_replaces_it(self):
        folder = self.work / 'reuse'
        first = cert_tool.ensure_cert(folder, backend='python')
        second = cert_tool.ensure_cert(folder, backend='python')
        self.assertTrue(first['generated'])
        self.assertFalse(second['generated'])
        self.assertEqual(first['sha256'], second['sha256'])
        replaced = cert_tool.ensure_cert(folder, backend='python', force=True)
        self.assertTrue(replaced['generated'])
        self.assertNotEqual(first['sha256'], replaced['sha256'])

    def test_mismatched_key_is_reported(self):
        folder = self.work / 'mismatch'
        first = cert_tool.ensure_cert(folder / 'a', backend='python')
        cert_tool.ensure_cert(folder / 'b', backend='python')
        shutil.copyfile(folder / 'b' / cert_tool.KEY_FILE, folder / 'a' / cert_tool.KEY_FILE)
        checks = cert_tool.verify_cert(Path(first['cert']), Path(folder / 'a' / cert_tool.KEY_FILE))
        self.assertTrue(any(not item['ok'] for item in checks))

    @unittest.skipUnless(shutil.which('openssl'), 'openssl is not installed')
    def test_openssl_backend_creates_valid_certificate(self):
        folder = self.work / 'openssl'
        hostile = self.work / 'hostile.cnf'
        hostile.write_text('\n'.join([
            '[ req ]',
            'default_bits = 2048',
            'distinguished_name = req_distinguished_name',
            'x509_extensions = v3_ca',
            '[ req_distinguished_name ]',
            'CN = Wrong Name',
            '[ v3_ca ]',
            'basicConstraints = critical,CA:TRUE',
            'subjectKeyIdentifier = hash',
            'authorityKeyIdentifier = keyid:always,issuer',
            'keyUsage = critical,keyCertSign',
            'extendedKeyUsage = clientAuth',
            'subjectAltName = DNS:evil.invalid',
            'nsCertType = server',
            '',
        ]), encoding='utf-8')
        with mock.patch.dict(os.environ, {'OPENSSL_CONF': str(hostile)}):
            info = cert_tool.ensure_cert(folder, backend='openssl')
        self.assertEqual(info['backend'], 'openssl')
        self.assertFalse(info['ca'])
        self.assertEqual(info['dns_names'], ['localhost'])
        self.assertEqual(sorted(info['ip_addresses']), ['127.0.0.1', '::1'])
        self.assertTrue(cert_tool.certificate_profile(info)[0])
        der_bytes = Path(info['der']).read_bytes()
        self.assertEqual([record['oid'] for record in cert_tool._tbs_extension_records(der_bytes)],
                         ['2.5.29.19', '2.5.29.15', '2.5.29.37', '2.5.29.17', '2.5.29.14', '2.5.29.35'])
        self.assertEqual(cert_tool.duplicate_extensions(der_bytes), [])
        checks = cert_tool.verify_cert(Path(info['cert']), Path(info['key']))
        self.assertEqual([item for item in checks if not item['ok']], [])
        names = {item['name'] for item in checks}
        self.assertIn('certificate profile', names)
        self.assertIn('no duplicate extensions', names)
        verified = _run(['openssl', 'verify', '-CAfile', info['cert'], info['cert']], cwd=str(folder), text=True, encoding='utf-8')
        self.assertEqual(verified.returncode, 0, verified.stderr)
        if os.name != 'nt':
            mode = stat.S_IMODE(os.stat(info['key']).st_mode)
            self.assertEqual(mode & 0o077, 0, oct(mode))

    def test_openssl_config_has_required_req_section(self):
        config = cert_tool._openssl_config(('localhost',), ('127.0.0.1', '::1'))
        lines = config.splitlines()
        for expected in (
            '[req]',
            'distinguished_name = formularly_dn',
            'prompt = no',
            'x509_extensions = formularly_ext',
            '[formularly_dn]',
            'CN = %s' % cert_tool.COMMON_NAME,
            'O = %s' % cert_tool.ORG_NAME,
            '[formularly_ext]',
            'basicConstraints = critical,CA:FALSE',
            'keyUsage = critical,digitalSignature,keyEncipherment',
            'extendedKeyUsage = serverAuth',
            'subjectAltName = DNS:localhost, IP:127.0.0.1, IP:::1',
            'subjectKeyIdentifier = hash',
            'authorityKeyIdentifier = keyid:always',
        ):
            self.assertIn(expected, lines)
        for forbidden in ('CA:TRUE', 'keyCertSign', 'cRLSign'):
            self.assertNotIn(forbidden, config)

    @unittest.skipUnless(shutil.which('openssl'), 'openssl is not installed')
    def test_generated_certificate_fields(self):
        for backend in ('python', 'openssl'):
            folder = self.work / ('fields-' + backend)
            info = cert_tool.ensure_cert(folder, backend=backend)
            self.assertFalse(info['ca'], backend)
            self.assertTrue(info['basic_constraints'], backend)
            self.assertTrue(info['basic_constraints_critical'], backend)
            self.assertEqual(info['key_usage'], ['digitalSignature', 'keyEncipherment'], backend)
            self.assertTrue(info['key_usage_critical'], backend)
            self.assertEqual(info['extended_key_usage'], ['serverAuth'], backend)
            self.assertTrue(cert_tool.certificate_profile(info)[0], backend)
            text = _run(['openssl', 'x509', '-in', info['cert'], '-noout', '-text'],
                        text=True, encoding='utf-8')
            self.assertEqual(text.returncode, 0, text.stderr)
            self.assertRegex(text.stdout, r'X509v3 Basic Constraints: critical\s+CA:FALSE')
            self.assertRegex(text.stdout, r'X509v3 Key Usage: critical\s+Digital Signature, Key Encipherment')
            self.assertNotIn('Certificate Sign', text.stdout)
            self.assertNotIn('CRL Sign', text.stdout)
            self.assertRegex(text.stdout, r'X509v3 Extended Key Usage:\s+TLS Web Server Authentication')
            self.assertRegex(text.stdout, r'DNS:localhost')
            self.assertRegex(text.stdout, r'IP Address:127\.0\.0\.1')
            self.assertRegex(text.stdout, r'IP Address:0:0:0:0:0:0:0:1')

    @unittest.skipUnless(shutil.which('openssl'), 'openssl is not installed')
    def test_ensure_replaces_legacy_ca_true_certificate(self):
        folder = self.work / 'legacy'
        folder.mkdir(parents=True, exist_ok=True)
        legacy_config = folder / 'legacy.cnf'
        legacy_config.write_text('\n'.join([
            '[req]',
            'distinguished_name = legacy_dn',
            'prompt = no',
            '[legacy_dn]',
            'CN = %s' % cert_tool.COMMON_NAME,
            'O = %s' % cert_tool.ORG_NAME,
            '[legacy_ext]',
            'basicConstraints = critical,CA:TRUE',
            'keyUsage = critical,digitalSignature,keyEncipherment,keyCertSign,cRLSign',
            'extendedKeyUsage = serverAuth',
            'subjectAltName = DNS:localhost,IP:127.0.0.1,IP:::1',
            '',
        ]), encoding='utf-8')
        made = _run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-sha256', '-nodes',
                     '-days', '397', '-config', str(legacy_config), '-extensions', 'legacy_ext',
                     '-keyout', str(folder / cert_tool.KEY_FILE), '-out', str(folder / cert_tool.CERT_FILE)],
                    text=True, encoding='utf-8')
        self.assertEqual(made.returncode, 0, made.stderr)
        legacy = cert_tool.read_cert_info(folder / cert_tool.CERT_FILE)
        self.assertTrue(legacy['ca'])
        self.assertFalse(cert_tool.certificate_profile(legacy)[0])
        checks = cert_tool.verify_cert(folder / cert_tool.CERT_FILE, folder / cert_tool.KEY_FILE)
        self.assertTrue(any(item['name'] == 'certificate profile' and not item['ok'] for item in checks))
        replaced = cert_tool.ensure_cert(folder, backend='python')
        self.assertTrue(replaced['generated'])
        self.assertFalse(replaced['ca'])
        self.assertTrue(cert_tool.certificate_profile(replaced)[0])

    @unittest.skipIf(os.name == 'nt', 'POSIX permissions are not available on Windows')
    def test_private_key_is_not_world_readable(self):
        mode = stat.S_IMODE(os.stat(self.py_info['key']).st_mode)
        self.assertEqual(mode & 0o077, 0, oct(mode))

    def test_command_line_ensure_verify_status_export(self):
        folder = self.work / 'cli'
        ensure = _run([sys.executable, str(CERT_PATH), 'ensure', '--dir', str(folder), '--backend', 'python', '--json'],
                      text=True, encoding='utf-8')
        self.assertEqual(ensure.returncode, 0, ensure.stderr)
        payload = json.loads(ensure.stdout)
        self.assertTrue(payload['generated'])
        self.assertTrue(Path(payload['cert']).is_file())
        verify = _run([sys.executable, str(CERT_PATH), 'verify', '--dir', str(folder), '--json'],
                      text=True, encoding='utf-8')
        self.assertEqual(verify.returncode, 0, verify.stderr)
        self.assertTrue(json.loads(verify.stdout)['ok'])
        status = _run([sys.executable, str(CERT_PATH), 'status', '--dir', str(folder), '--json'],
                      text=True, encoding='utf-8')
        self.assertEqual(status.returncode, 0, status.stderr)
        status_payload = json.loads(status.stdout)
        self.assertTrue(status_payload['present'])
        self.assertIn('dns_names', status_payload)
        exported = _run([sys.executable, str(CERT_PATH), 'export', '--dir', str(folder), '--json'],
                        text=True, encoding='utf-8')
        self.assertEqual(exported.returncode, 0, exported.stderr)
        der_path = Path(json.loads(exported.stdout)['der'])
        self.assertTrue(der_path.is_file())
        self.assertEqual(der_path.read_bytes()[:1], b'\x30')

    def test_trust_state_is_reported_without_raising(self):
        trusted, detail = cert_tool.is_trusted(Path(self.py_info['cert']))
        self.assertIn(trusted, (True, False, None))
        self.assertIsInstance(detail, str)


class DoctorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = _temp_dir('office-doctor-')
        cls.cert_dir = cls.work / 'cert'
        cls.cert = cert_tool.ensure_cert(cls.cert_dir, backend='python')
        cls.version = doctor._read_version(REPO)[0]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def _doctor_json(self, *args: str, env: dict | None = None) -> tuple[int, dict]:
        base = ['--repo', str(REPO), '--cert', self.cert['cert'], '--key', self.cert['key'], '--json']
        proc = _run([sys.executable, str(DOCTOR_PATH), *base, *args],
                    text=True, encoding='utf-8', env=env)
        try:
            payload = json.loads(proc.stdout)
        except Exception as exc:  # surface stdout in the failure message
            self.fail('doctor did not print JSON (%s): %s\n%s' % (exc, proc.stdout[:500], proc.stderr[:500]))
        return proc.returncode, payload

    def test_http_readiness_check_passes(self):
        code, payload = self._doctor_json('--skip-protocol')
        self.assertEqual(code, 0, json.dumps([c for c in payload['checks'] if c['status'] == 'FAIL'], indent=2))
        self.assertTrue(payload['ok'])
        self.assertEqual(payload['counts']['fail'], 0)
        ids = {item['id'] for item in payload['checks']}
        for expected in ('manifest.document.root', 'manifest.presentation.resources', 'taskpane.word.ids',
                         'taskpane.powerpoint.ids', 'server.health.ok', 'server.export.pptx', 'server.export.docx'):
            self.assertIn(expected, ids)
        statuses = {item['id']: item['status'] for item in payload['checks']}
        self.assertEqual(statuses['manifest.document.version.match'], 'PASS')
        self.assertEqual(statuses['server.health.version'], 'PASS')

    def test_https_readiness_check_passes(self):
        code, payload = self._doctor_json('--https', '--skip-protocol')
        self.assertEqual(code, 0, json.dumps([c for c in payload['checks'] if c['status'] == 'FAIL'], indent=2))
        self.assertEqual(payload['counts']['fail'], 0)
        statuses = {item['id']: item['status'] for item in payload['checks']}
        self.assertEqual(statuses['cert.san.localhost'], 'PASS')
        self.assertEqual(statuses['cert.keypair'], 'PASS')
        self.assertEqual(statuses['server.health.ok'], 'PASS')
        self.assertIn(statuses['cert.trusted'], ('PASS', 'WARN', 'SKIP'))

    def test_live_server_mode_passes(self):
        sys.path.insert(0, str(REPO))
        import equation_editor.server as server_module
        server = server_module.make_server('127.0.0.1', 0, quiet=True)
        port = server.server_address[1]
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            code, payload = self._doctor_json('--live', 'http://127.0.0.1:%d' % port, '--skip-protocol')
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(code, 0, json.dumps([c for c in payload['checks'] if c['status'] == 'FAIL'], indent=2))
        ids = {item['id'] for item in payload['checks']}
        self.assertIn('server.health.ok', ids)
        self.assertIn('server.export.pptx', ids)

    def test_version_mismatch_fails_the_check(self):
        code, payload = self._doctor_json('--expect-version', '9.9.9.9', '--skip-server', '--skip-protocol')
        self.assertEqual(code, 1)
        failed = [item for item in payload['checks'] if item['status'] == 'FAIL']
        self.assertTrue(any(item['id'].endswith('version.match') for item in failed))
        self.assertFalse(payload['ok'])

    def test_text_output_is_ascii_safe_for_windows_consoles(self):
        proc = _run([sys.executable, str(DOCTOR_PATH), '--repo', str(REPO), '--cert', self.cert['cert'],
                     '--key', self.cert['key'], '--skip-server', '--skip-protocol'])
        self.assertEqual(proc.returncode, 0, proc.stderr.decode('utf-8', 'replace'))
        text = proc.stdout.decode('utf-8')
        text.encode('cp1252')  # raises UnicodeEncodeError if a console cannot print it
        self.assertIn('Summary:', text)
        self.assertIn('Formularly Office add-in readiness check', text)

    def test_protocol_checks_report_without_failing_the_run(self):
        env = dict(os.environ)
        env['PATH'] = str(self.work / 'empty-bin')
        os.makedirs(env['PATH'], exist_ok=True)
        code, payload = self._doctor_json('--skip-server', env=env)
        self.assertEqual(code, 0, json.dumps([c for c in payload['checks'] if c['status'] == 'FAIL'], indent=2))
        protocol = [item for item in payload['checks'] if item['group'] == 'protocol']
        self.assertTrue(protocol)
        self.assertTrue(all(item['status'] in ('PASS', 'WARN', 'SKIP') for item in protocol))

    @unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('sh'), 'Linux shell checks')
    def test_linux_protocol_checks_pass_with_fake_xdg_mime(self):
        fake_bin = self.work / 'fake-bin'
        fake_bin.mkdir(exist_ok=True)
        script = fake_bin / 'xdg-mime'
        script.write_text(
            '#!/bin/sh\n'
            'if [ "$1" = "query" ] && [ "$2" = "default" ]; then\n'
            '  case "$3" in\n'
            '    x-scheme-handler/formularly) echo "formularly.desktop"; exit 0 ;;\n'
            '    application/x-formularly-eqe) echo "formularly-eqe.desktop"; exit 0 ;;\n'
            '  esac\n'
            '  exit 1\n'
            'fi\n'
            'if [ "$1" = "query" ] && [ "$2" = "filetype" ]; then echo "application/x-formularly-eqe"; exit 0; fi\n'
            'exit 1\n', encoding='utf-8')
        script.chmod(0o755)
        data_home = self.work / 'xdg-data'
        apps = data_home / 'applications'
        apps.mkdir(parents=True, exist_ok=True)
        (apps / 'formularly.desktop').write_text('[Desktop Entry]\nType=Application\nName=Formularly\nExec=/opt/formularly %U\n', encoding='utf-8')
        (apps / 'formularly-eqe.desktop').write_text('[Desktop Entry]\nType=Application\nName=Formularly Equation\nExec=/opt/formularly %f\n', encoding='utf-8')
        env = dict(os.environ)
        env['PATH'] = str(fake_bin) + os.pathsep + env.get('PATH', '')
        env['XDG_DATA_HOME'] = str(data_home)
        code, payload = self._doctor_json('--skip-server', env=env)
        self.assertEqual(code, 0, json.dumps([c for c in payload['checks'] if c['status'] == 'FAIL'], indent=2))
        statuses = {item['id']: item['status'] for item in payload['checks']}
        self.assertEqual(statuses.get('protocol.linux.url'), 'PASS')
        self.assertEqual(statuses.get('protocol.linux.eqe'), 'PASS')

    def test_manifest_validation_reports_broken_files(self):
        broken = self.work / 'broken-repo'
        shutil.copytree(REPO / 'office', broken / 'office')
        manifest = broken / 'office' / 'word-addin' / 'manifest.xml'
        text = manifest.read_text(encoding='utf-8')
        text = text.replace('https://localhost:8443/office/word-addin/taskpane.html', 'https://localhost:8443/office/word-addin/missing-page.html')
        text = re.sub(r'<Version>[^<]+</Version>', '<Version>0.0.0.1</Version>', text)
        manifest.write_text(text, encoding='utf-8')
        page = broken / 'office' / 'word-addin' / 'taskpane.html'
        page.write_text(page.read_text(encoding='utf-8').replace('office.js', 'removed.js'), encoding='utf-8')
        report = doctor.Report()
        doctor.validate_manifest(report, broken, doctor.WORD_MANIFEST, 'Document', 'https://localhost:8443', self.version)
        failed = {item['id'] for item in report.checks if item['status'] == 'FAIL'}
        self.assertIn('manifest.document.version.match', failed)
        self.assertIn('manifest.document.files', failed)
        doctor.check_taskpane(report, broken, 'word', {'urls': [('SourceLocation', 'https://localhost:8443/office/word-addin/taskpane.html', 'SourceLocation')]})
        failed = {item['id'] for item in report.checks if item['status'] == 'FAIL'}
        self.assertTrue(any('officejs' in item for item in failed))

    def test_url_mapping_rejects_escaping_paths(self):
        self.assertEqual(doctor.url_to_repo_file('https://localhost:8443/office/word-addin/taskpane.html', REPO),
                         (REPO / 'office' / 'word-addin' / 'taskpane.html').resolve())
        self.assertEqual(doctor.url_to_repo_file('https://localhost:8443/', REPO), (REPO / 'app' / 'index.html').resolve())
        self.assertIsNone(doctor.url_to_repo_file('https://localhost:8443/office/../../etc/passwd', REPO))
        self.assertIsNone(doctor.url_to_repo_file('https://localhost:8443/office/..%2f..%2fetc/passwd', REPO))

    def test_rewrite_url_keeps_path_and_query(self):
        rewritten = doctor.rewrite_url('https://localhost:8443/office/word-addin/taskpane.html?action=calculate', 'http://127.0.0.1:9999')
        self.assertEqual(rewritten, 'http://127.0.0.1:9999/office/word-addin/taskpane.html?action=calculate')

    def test_doctor_help_lists_options(self):
        proc = _run([sys.executable, str(DOCTOR_PATH), '--help'], text=True, encoding='utf-8')
        self.assertEqual(proc.returncode, 0)
        for flag in ('--https', '--live', '--json', '--skip-server', '--skip-protocol'):
            self.assertIn(flag, proc.stdout)


class SideloadScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = _temp_dir('office-sideload-')
        cls.home = cls.work / 'home'
        cls.home.mkdir()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def _env(self) -> dict:
        env = dict(os.environ)
        env['HOME'] = str(self.home)
        env['XDG_DATA_HOME'] = str(self.home / 'share')
        return env

    @unittest.skipUnless(shutil.which('sh'), 'POSIX shell is not available')
    def test_shell_syntax(self):
        proc = _run(['sh', '-n', str(SIDELOAD_SH)], text=True, encoding='utf-8')
        self.assertEqual(proc.returncode, 0, proc.stderr)

    @unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('sh'), 'Linux staging mode')
    def test_linux_install_status_uninstall_round_trip(self):
        env = self._env()
        missing = _run(['sh', str(SIDELOAD_SH), 'status'], env=env, text=True, encoding='utf-8')
        self.assertEqual(missing.returncode, 1)
        self.assertIn('[MISSING] word', missing.stdout)
        install = _run(['sh', str(SIDELOAD_SH), 'install'], env=env, text=True, encoding='utf-8')
        self.assertEqual(install.returncode, 0, install.stderr)
        stage = self.home / 'share' / 'formularly' / 'office-addins'
        word = stage / 'word-manifest.xml'
        powerpoint = stage / 'powerpoint-manifest.xml'
        self.assertTrue(word.is_file())
        self.assertTrue(powerpoint.is_file())
        self.assertEqual(word.read_bytes(), (REPO / 'office' / 'word-addin' / 'manifest.xml').read_bytes())
        status = _run(['sh', str(SIDELOAD_SH), 'status'], env=env, text=True, encoding='utf-8')
        self.assertEqual(status.returncode, 0, status.stdout)
        self.assertIn('[OK] word: staged', status.stdout)
        uninstall = _run(['sh', str(SIDELOAD_SH), 'uninstall'], env=env, text=True, encoding='utf-8')
        self.assertEqual(uninstall.returncode, 0, uninstall.stderr)
        self.assertFalse(word.exists())
        self.assertFalse(powerpoint.exists())

    @unittest.skipUnless(sys.platform.startswith('linux') and shutil.which('sh'), 'Linux staging mode')
    def test_single_app_install_only_copies_that_manifest(self):
        env = self._env()
        env['XDG_DATA_HOME'] = str(self.home / 'share-word-only')
        install = _run(['sh', str(SIDELOAD_SH), 'install', '--app', 'word'], env=env, text=True, encoding='utf-8')
        self.assertEqual(install.returncode, 0, install.stderr)
        stage = self.home / 'share-word-only' / 'formularly' / 'office-addins'
        self.assertTrue((stage / 'word-manifest.xml').is_file())
        self.assertFalse((stage / 'powerpoint-manifest.xml').exists())

    @unittest.skipUnless(shutil.which('sh'), 'POSIX shell is not available')
    def test_bad_arguments_are_rejected(self):
        proc = _run(['sh', str(SIDELOAD_SH), '--app', 'excel'], text=True, encoding='utf-8')
        self.assertEqual(proc.returncode, 2)

    def test_scripts_are_ascii(self):
        for path in (DOCTOR_PATH, CERT_PATH, SIDELOAD_SH, SIDELOAD_PS1, CHECK_PS1, CATALOG_PS1):
            data = path.read_bytes()
            data.decode('ascii')

    def _pwsh(self) -> str | None:
        return os.environ.get('PWSH') or shutil.which('pwsh') or shutil.which('powershell')

    def test_powershell_scripts_parse(self):
        pwsh = self._pwsh()
        if not pwsh:
            self.skipTest('PowerShell is not installed')
        parser_script = self.work / 'parse.ps1'
        parser_script.write_text(
            '$failed = 0\n'
            'foreach ($f in $args) {\n'
            '    $tokens = $null\n'
            '    $errors = $null\n'
            '    [System.Management.Automation.Language.Parser]::ParseFile($f, [ref]$tokens, [ref]$errors) | Out-Null\n'
            '    if ($errors.Count -gt 0) {\n'
            '        $failed = 1\n'
            '        $errors | ForEach-Object { Write-Output $_.Message }\n'
            '    }\n'
            '}\n'
            'exit $failed\n', encoding='utf-8')
        proc = _run([pwsh, '-NoProfile', '-File', str(parser_script), str(SIDELOAD_PS1), str(CHECK_PS1), str(CATALOG_PS1)],
                    text=True, encoding='utf-8')
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_powershell_check_wrapper_runs(self):
        pwsh = self._pwsh()
        if not pwsh:
            self.skipTest('PowerShell is not installed')
        proc = _run([pwsh, '-NoProfile', '-File', str(CHECK_PS1), '-SkipProtocol'], text=True, encoding='utf-8', timeout=240)
        # The wrapper passes -SkipProtocol through to the doctor; a missing Python is the only allowed failure.
        self.assertIn(proc.returncode, (0, 1), proc.stderr)
        if proc.returncode == 1:
            self.assertIn('Python 3.10', proc.stderr + proc.stdout)
        else:
            self.assertIn('Summary:', proc.stdout)


if __name__ == '__main__':
    unittest.main(verbosity=2)
