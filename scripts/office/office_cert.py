#!/usr/bin/env python3
"""Create and trust the local HTTPS certificate used by the Office add-ins.

Office add-ins load their task panes from https://localhost:8443, so the
browser or Office WebView must trust the certificate the local server uses.
This helper generates that certificate without requiring OpenSSL on Windows,
writes localhost-cert.pem and localhost-key.pem into the per-user certificate
folder the server already uses (FORMULARLY_TLS_DIR, then
FORMULARLY_HOME/data/certificates, then the platform data folder), and
installs or removes it in the per-user trust store of Windows, macOS or Linux.

Commands:
  ensure    create or reuse the certificate (PEM key, PEM certificate, DER copy)
  status    show certificate details and whether the trust store holds it
  verify    check the key pair, subject alternative names and a real TLS handshake
  trust     add the certificate to the current user's trust store
  untrust   remove it again
  export    print the path of the DER/PEM copy for manual import

Only the Python standard library is used. The generated key is a development
key for this computer; do not distribute it.
"""
from __future__ import annotations

import argparse
import base64
import calendar
import hashlib
import ipaddress
import json
import os
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent


def default_cert_dir(env=None) -> Path:
    """Per-user certificate folder, matching the native application."""
    values = os.environ if env is None else env

    def nonempty(name: str) -> str:
        value = values.get(name, '')
        return value.strip() if isinstance(value, str) else ''

    tls = nonempty('FORMULARLY_TLS_DIR')
    if tls:
        return Path(tls).expanduser()
    home_override = nonempty('FORMULARLY_HOME')
    if home_override:
        return Path(home_override).expanduser() / 'data' / 'certificates'
    home_value = nonempty('HOME') or nonempty('USERPROFILE')
    home = Path(home_value).expanduser() if home_value else Path.home()
    if os.name == 'nt':
        local = nonempty('LOCALAPPDATA') or nonempty('APPDATA')
        base = Path(local).expanduser() if local else home / 'AppData' / 'Local'
        return base / 'Formularly' / 'certificates'
    if sys.platform == 'darwin':
        return home / 'Library' / 'Application Support' / 'Formularly' / 'certificates'
    xdg = nonempty('XDG_DATA_HOME')
    base = Path(xdg).expanduser() if xdg else home / '.local' / 'share'
    return base / 'formularly' / 'certificates'


DEFAULT_DIR = default_cert_dir()
CERT_FILE = 'localhost-cert.pem'
KEY_FILE = 'localhost-key.pem'
DER_FILE = 'localhost-cert.cer'
COMMON_NAME = 'Formularly Local Development'
ORG_NAME = 'Formularly'
DEFAULT_HOSTNAMES = ('localhost',)
DEFAULT_IPS = ('127.0.0.1', '::1')
MIN_VALID_DAYS = 7

# --- minimal ASN.1 DER encoding -------------------------------------------------


def _der_len(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    body = n.to_bytes((n.bit_length() + 7) // 8, 'big')
    return bytes([0x80 | len(body)]) + body


def _der(tag: int, content: bytes) -> bytes:
    return bytes([tag]) + _der_len(len(content)) + content


def _der_int(value: int) -> bytes:
    if value < 0:
        raise ValueError('negative integers are not encoded')
    if value == 0:
        return _der(0x02, b'\x00')
    body = value.to_bytes((value.bit_length() + 7) // 8, 'big')
    if body[0] & 0x80:
        body = b'\x00' + body
    return _der(0x02, body)


def _der_seq(*parts: bytes) -> bytes:
    return _der(0x30, b''.join(parts))


def _der_set(*parts: bytes) -> bytes:
    return _der(0x31, b''.join(parts))


def _der_null() -> bytes:
    return b'\x05\x00'


def _der_bool(value: bool) -> bytes:
    return _der(0x01, b'\xff' if value else b'\x00')


def _der_oid(dotted: str) -> bytes:
    nums = [int(x) for x in dotted.split('.')]
    body = bytearray([40 * nums[0] + nums[1]])
    for num in nums[2:]:
        if num < 0x80:
            body.append(num)
            continue
        chunks = []
        while num:
            chunks.append(num & 0x7F)
            num >>= 7
        chunks.reverse()
        for i, chunk in enumerate(chunks):
            body.append(chunk | (0x80 if i < len(chunks) - 1 else 0))
    return _der(0x06, bytes(body))


def _der_octet(body: bytes) -> bytes:
    return _der(0x04, body)


def _der_bitstring(body: bytes, unused: int = 0) -> bytes:
    return _der(0x03, bytes([unused]) + body)


def _der_time(when: float) -> bytes:
    stamp = time.gmtime(when)
    if stamp.tm_year >= 2050:
        return _der(0x18, time.strftime('%Y%m%d%H%M%SZ', stamp).encode('ascii'))
    return _der(0x17, time.strftime('%y%m%d%H%M%SZ', stamp).encode('ascii'))


def _der_name(common_name: str, org: str) -> bytes:
    def rdn(oid: str, text: str) -> bytes:
        return _der_set(_der_seq(_der_oid(oid), _der(0x0C, text.encode('utf-8'))))

    return _der_seq(rdn('2.5.4.3', common_name), rdn('2.5.4.10', org))


# --- RSA keys -------------------------------------------------------------------


def _small_primes(limit: int = 5000) -> list[int]:
    flags = bytearray([1]) * (limit + 1)
    flags[0:2] = b'\x00\x00'
    for i in range(2, int(limit ** 0.5) + 1):
        if flags[i]:
            flags[i * i:limit + 1:i] = b'\x00' * len(flags[i * i:limit + 1:i])
    return [i for i in range(limit + 1) if flags[i]]


_SMALL_PRIMES = _small_primes()


def _is_probable_prime(candidate: int) -> bool:
    if candidate < 2:
        return False
    for prime in _SMALL_PRIMES[:50]:
        if candidate % prime == 0:
            return candidate == prime
    d = candidate - 1
    r = 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for base in _SMALL_PRIMES[1:25]:
        value = pow(base, d, candidate)
        if value in (1, candidate - 1):
            continue
        for _ in range(r - 1):
            value = value * value % candidate
            if value == candidate - 1:
                break
        else:
            return False
    return True


def _generate_prime(bits: int) -> int:
    while True:
        candidate = secrets.randbits(bits) | (1 << (bits - 1)) | 1
        if any(candidate % prime == 0 for prime in _SMALL_PRIMES):
            continue
        if _is_probable_prime(candidate):
            return candidate


def generate_rsa_key(bits: int = 2048, exponent: int = 65537) -> dict:
    """Return an RSA key as integers (n, e, d, p, q and CRT parameters)."""
    if bits < 2048 or bits % 256 != 0:
        raise ValueError('RSA key size must be a multiple of 256 and at least 2048 bits')
    half = bits // 2
    while True:
        p = _generate_prime(half)
        q = _generate_prime(half)
        if p == q:
            continue
        if (p - 1) % exponent == 0 or (q - 1) % exponent == 0:
            continue
        n = p * q
        if n.bit_length() != bits:
            continue
        break
    d = pow(exponent, -1, (p - 1) * (q - 1))
    return {
        'n': n, 'e': exponent, 'd': d, 'p': p, 'q': q,
        'dmp1': d % (p - 1), 'dmq1': d % (q - 1), 'iqmp': pow(q, -1, p),
    }


def _pem(label: str, der: bytes) -> str:
    body = base64.b64encode(der).decode('ascii')
    lines = [body[i:i + 64] for i in range(0, len(body), 64)]
    return '-----BEGIN %s-----\n%s\n-----END %s-----\n' % (label, '\n'.join(lines), label)


def _rsa_private_key_pem(key: dict) -> str:
    pkcs1 = _der_seq(
        _der_int(0), _der_int(key['n']), _der_int(key['e']), _der_int(key['d']),
        _der_int(key['p']), _der_int(key['q']), _der_int(key['dmp1']),
        _der_int(key['dmq1']), _der_int(key['iqmp']),
    )
    pkcs8 = _der_seq(
        _der_int(0),
        _der_seq(_der_oid('1.2.840.113549.1.1.1'), _der_null()),
        _der_octet(pkcs1),
    )
    return _pem('PRIVATE KEY', pkcs8)


def _rsa_public_der(key: dict) -> bytes:
    return _der_seq(_der_int(key['n']), _der_int(key['e']))


# --- certificate generation -----------------------------------------------------


def _general_names(hostnames, ips) -> bytes:
    names = []
    for host in hostnames:
        names.append(_der(0x82, host.encode('ascii')))
    for ip in ips:
        names.append(_der(0x87, ipaddress.ip_address(ip).packed))
    return _der_seq(*names)


def generate_self_signed(hostnames=DEFAULT_HOSTNAMES, ips=DEFAULT_IPS,
                         days: int = 397, bits: int = 2048) -> tuple[str, str, bytes]:
    """Create a self-signed local development certificate.

    Returns (certificate PEM, private key PEM, certificate DER).
    """
    key = generate_rsa_key(bits)
    now = time.time()
    not_before = now - 300
    not_after = now + int(days) * 86400
    spki = _der_seq(
        _der_seq(_der_oid('1.2.840.113549.1.1.1'), _der_null()),
        _der_bitstring(_rsa_public_der(key)),
    )
    name = _der_name(COMMON_NAME, ORG_NAME)
    # Leaf profile: digitalSignature and keyEncipherment only (not a certificate authority).
    key_usage = _der_bitstring(bytes([0xA0]), 5)
    ski = hashlib.sha1(_rsa_public_der(key)).digest()
    extensions = [
        _der_seq(_der_oid('2.5.29.19'), _der_bool(True), _der_octet(_der_seq())),
        _der_seq(_der_oid('2.5.29.15'), _der_bool(True), _der_octet(key_usage)),
        _der_seq(_der_oid('2.5.29.37'), _der_octet(_der_seq(_der_oid('1.3.6.1.5.5.7.3.1')))),
        _der_seq(_der_oid('2.5.29.14'), _der_octet(_der_octet(ski))),
        _der_seq(_der_oid('2.5.29.35'), _der_octet(_der_seq(_der(0x80, ski)))),
        _der_seq(_der_oid('2.5.29.17'), _der_octet(_general_names(hostnames, ips))),
    ]
    serial = secrets.randbits(120) | (1 << 119)
    tbs = _der_seq(
        _der(0xA0, _der_int(2)),
        _der_int(serial),
        _der_seq(_der_oid('1.2.840.113549.1.1.11'), _der_null()),
        name,
        _der_seq(_der_time(not_before), _der_time(not_after)),
        name,
        spki,
        _der(0xA3, _der_seq(*extensions)),
    )
    digest_info = bytes.fromhex('3031300d060960864801650304020105000420') + hashlib.sha256(tbs).digest()
    size = (key['n'].bit_length() + 7) // 8
    padding = b'\xff' * (size - len(digest_info) - 3)
    block = b'\x00\x01' + padding + b'\x00' + digest_info
    signature = pow(int.from_bytes(block, 'big'), key['d'], key['n']).to_bytes(size, 'big')
    cert_der = _der_seq(
        tbs,
        _der_seq(_der_oid('1.2.840.113549.1.1.11'), _der_null()),
        _der_bitstring(signature),
    )
    return _pem('CERTIFICATE', cert_der), _rsa_private_key_pem(key), cert_der


# --- minimal DER reading --------------------------------------------------------


def _read_tlv(data: bytes, pos: int = 0) -> tuple[int, bytes, int]:
    if pos + 2 > len(data):
        raise ValueError('truncated DER value')
    tag = data[pos]
    pos += 1
    first = data[pos]
    pos += 1
    if first & 0x80:
        count = first & 0x7F
        if count == 0 or pos + count > len(data):
            raise ValueError('unsupported DER length')
        length = int.from_bytes(data[pos:pos + count], 'big')
        pos += count
    else:
        length = first
    if pos + length > len(data):
        raise ValueError('truncated DER content')
    return tag, data[pos:pos + length], pos + length


def _children(data: bytes) -> list[tuple[int, bytes]]:
    out = []
    pos = 0
    while pos < len(data):
        tag, body, pos = _read_tlv(data, pos)
        out.append((tag, body))
    return out


def _decode_oid(body: bytes) -> str:
    if not body:
        return ''
    first = body[0]
    parts = [first // 40, first % 40]
    value = 0
    for byte in body[1:]:
        value = (value << 7) | (byte & 0x7F)
        if not byte & 0x80:
            parts.append(value)
            value = 0
    return '.'.join(str(p) for p in parts)


def _parse_time(tag: int, body: bytes) -> float:
    text = body.decode('ascii')
    fmt = '%y%m%d%H%M%SZ' if tag == 0x17 else '%Y%m%d%H%M%SZ'
    return float(calendar.timegm(time.strptime(text, fmt)))


def pem_to_der(data: bytes) -> bytes:
    text = data.decode('ascii', 'replace') if isinstance(data, bytes) else str(data)
    if '-----BEGIN' not in text:
        return data if isinstance(data, bytes) else text.encode('ascii')
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.startswith('-----')]
    return base64.b64decode(''.join(lines))


KEY_USAGE_NAMES = (
    'digitalSignature', 'nonRepudiation', 'keyEncipherment', 'dataEncipherment',
    'keyAgreement', 'keyCertSign', 'cRLSign', 'encipherOnly', 'decipherOnly',
)
EXTENDED_KEY_USAGE_NAMES = {
    '1.3.6.1.5.5.7.3.1': 'serverAuth',
    '1.3.6.1.5.5.7.3.2': 'clientAuth',
    '1.3.6.1.5.5.7.3.3': 'codeSigning',
    '1.3.6.1.5.5.7.3.4': 'emailProtection',
    '1.3.6.1.5.5.7.3.8': 'timeStamping',
    '1.3.6.1.5.5.7.3.9': 'OCSPSigning',
}


def _tbs_extension_records(der: bytes) -> list[dict]:
    """Return the certificate extensions with their criticality and DER value."""
    tag, outer, _ = _read_tlv(der)
    if tag != 0x30:
        raise ValueError('certificate is not a DER sequence')
    parts = _children(outer)
    if len(parts) < 3:
        raise ValueError('certificate structure is incomplete')
    tbs_tag, tbs = parts[0]
    if tbs_tag != 0x30:
        raise ValueError('certificate body is not a sequence')
    fields = _children(tbs)
    index = 1 if fields and fields[0][0] == 0xA0 else 0
    records = []
    for tag, body in fields[index + 6:]:
        if tag != 0xA3:
            continue
        wrapper = _children(body)
        if not wrapper:
            continue
        for ext_tag, ext_body in _children(wrapper[0][1]):
            if ext_tag != 0x30:
                continue
            ext_parts = _children(ext_body)
            if not ext_parts:
                continue
            oid = _decode_oid(ext_parts[0][1])
            critical = (len(ext_parts) >= 3 and ext_parts[1][0] == 0x01
                        and ext_parts[1][1] != b'\x00')
            records.append({'oid': oid, 'critical': critical, 'value': ext_parts[-1][1]})
    return records


def duplicate_extensions(cert_data) -> list[str]:
    raw = cert_data.read_bytes() if isinstance(cert_data, Path) else cert_data
    seen = set()
    duplicates = []
    for record in _tbs_extension_records(pem_to_der(raw)):
        if record['oid'] in seen and record['oid'] not in duplicates:
            duplicates.append(record['oid'])
        seen.add(record['oid'])
    return duplicates


def certificate_profile(info: dict) -> tuple[bool, str]:
    usages = info.get('key_usage', [])
    allowed = ('digitalSignature', 'keyEncipherment')
    key_usage_ok = (info.get('key_usage_critical') is True
                    and 'digitalSignature' in usages
                    and 'keyEncipherment' in usages
                    and all(name in allowed for name in usages))
    ok = (info.get('basic_constraints') is True
          and info.get('basic_constraints_critical') is True
          and info.get('ca') is False
          and key_usage_ok
          and info.get('server_auth') is True)
    constraint = ('CA:TRUE' if info.get('ca') else 'CA:FALSE') if info.get('basic_constraints') else '(missing)'
    detail = ('basicConstraints %s%s | keyUsage %s%s | EKU %s' % (
        constraint,
        ' critical' if info.get('basic_constraints_critical') else '',
        ', '.join(usages) or '(none)',
        ' critical' if info.get('key_usage_critical') else '',
        ', '.join(info.get('extended_key_usage', [])) or '(none)'))
    return ok, detail


def read_cert_info(cert_data) -> dict:
    """Parse the parts of an X.509 certificate this tool reports on."""
    raw = cert_data.read_bytes() if isinstance(cert_data, Path) else cert_data
    der = pem_to_der(raw)
    tag, outer, _ = _read_tlv(der)
    if tag != 0x30:
        raise ValueError('certificate is not a DER sequence')
    parts = _children(outer)
    if len(parts) < 3:
        raise ValueError('certificate structure is incomplete')
    tbs_tag, tbs = parts[0]
    if tbs_tag != 0x30:
        raise ValueError('certificate body is not a sequence')
    fields = _children(tbs)
    index = 0
    if fields and fields[0][0] == 0xA0:
        index = 1
    serial = int.from_bytes(fields[index][1], 'big')
    validity = _children(fields[index + 3][1])
    not_before = _parse_time(validity[0][0], validity[0][1])
    not_after = _parse_time(validity[1][0], validity[1][1])
    spki = _children(fields[index + 5][1])
    key_bits = 0
    if len(spki) >= 2 and spki[1][0] == 0x03:
        inner = _children(spki[1][1][1:])
        if inner and inner[0][0] == 0x30:
            numbers = _children(inner[0][1])
            if numbers:
                key_bits = int.from_bytes(numbers[0][1], 'big').bit_length()
    info = {
        'der': der,
        'sha1': hashlib.sha1(der).hexdigest().upper(),
        'sha256': hashlib.sha256(der).hexdigest().upper(),
        'serial': format(serial, 'X'),
        'not_before': not_before,
        'not_after': not_after,
        'days_left': int((not_after - time.time()) // 86400),
        'dns_names': [],
        'ip_addresses': [],
        'ca': False,
        'basic_constraints': False,
        'basic_constraints_critical': False,
        'key_usage': [],
        'key_usage_critical': False,
        'extended_key_usage': [],
        'server_auth': False,
        'key_bits': key_bits,
    }
    for record in _tbs_extension_records(der):
        oid = record['oid']
        critical = record['critical']
        value = record['value']
        if oid == '2.5.29.17':
            container = _children(value)
            if not container:
                continue
            for name_tag, name_body in _children(container[0][1]):
                if name_tag == 0x82:
                    info['dns_names'].append(name_body.decode('ascii', 'replace'))
                elif name_tag == 0x87:
                    info['ip_addresses'].append(str(ipaddress.ip_address(name_body)))
        elif oid == '2.5.29.19':
            container = _children(value)
            if not container or container[0][0] != 0x30:
                continue
            info['basic_constraints'] = True
            info['basic_constraints_critical'] = critical
            inner = _children(container[0][1])
            info['ca'] = bool(inner and inner[0][0] == 0x01 and inner[0][1] != b'\x00')
        elif oid == '2.5.29.15':
            container = _children(value)
            if not container or container[0][0] != 0x03 or len(container[0][1]) < 2:
                continue
            info['key_usage_critical'] = critical
            bits = container[0][1]
            data = bits[1:]
            bit_count = len(data) * 8 - bits[0]
            for i in range(len(KEY_USAGE_NAMES)):
                if i >= bit_count:
                    break
                if data[i // 8] & (0x80 >> (i % 8)):
                    info['key_usage'].append(KEY_USAGE_NAMES[i])
        elif oid == '2.5.29.37':
            container = _children(value)
            if not container or container[0][0] != 0x30:
                continue
            for name_tag, name_body in _children(container[0][1]):
                if name_tag != 0x06:
                    continue
                eku = _decode_oid(name_body)
                info['extended_key_usage'].append(EXTENDED_KEY_USAGE_NAMES.get(eku, eku))
            info['server_auth'] = 'serverAuth' in info['extended_key_usage']
    return info


# --- trust store helpers --------------------------------------------------------


def _run(cmd: list[str], timeout: int = 60) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              timeout=timeout, encoding='utf-8', errors='replace')
        return proc.returncode, proc.stdout or '', proc.stderr or ''
    except FileNotFoundError:
        return 127, '', 'program not found: %s' % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, '', 'command timed out: %s' % ' '.join(cmd[:2])


def _login_keychain() -> Path:
    home = Path.home()
    modern = home / 'Library' / 'Keychains' / 'login.keychain-db'
    return modern if modern.exists() else home / 'Library' / 'Keychains' / 'login.keychain'


def is_trusted(cert_path: Path | None = None, name: str = COMMON_NAME) -> tuple[bool | None, str]:
    """Return (trusted, detail). None means the platform cannot be queried here."""
    cert_path = Path(cert_path or (DEFAULT_DIR / CERT_FILE))
    if not cert_path.exists():
        return None, 'certificate file not found: %s' % cert_path
    info = read_cert_info(cert_path)
    if sys.platform == 'win32':
        rc, out, err = _run(['certutil', '-user', '-store', 'Root'])
        if rc != 0 and not out:
            return None, 'certutil unavailable: %s' % (err.strip() or 'exit %d' % rc)
        compact = ''.join(out.split()).upper()
        if info['sha1'] in compact:
            return True, 'SHA-1 %s found in CurrentUser\\Root' % info['sha1']
        return False, 'SHA-1 %s not found in CurrentUser\\Root' % info['sha1']
    if sys.platform == 'darwin':
        rc, out, err = _run(['security', 'verify-cert', '-c', str(cert_path), '-p', 'ssl', '-s', 'localhost'])
        if rc == 0:
            return True, 'security verify-cert trusted the certificate for localhost'
        return False, (err.strip() or out.strip() or 'security verify-cert failed')
    # Linux and other POSIX systems: Chromium/Edge use the NSS database.
    nss_dir = Path.home() / '.pki' / 'nssdb'
    if shutil.which('certutil') and (nss_dir / 'cert9.db').exists():
        rc, out, err = _run(['certutil', '-L', '-d', 'sql:%s' % nss_dir, '-n', name, '-a'])
        if rc == 0 and out.strip():
            try:
                stored = hashlib.sha1(pem_to_der(out.encode('ascii'))).hexdigest().upper()
            except Exception:
                stored = ''
            if stored == info['sha1']:
                return True, 'certificate %s present in the NSS database %s' % (name, nss_dir)
        return False, 'certificate %s not found in the NSS database %s' % (name, nss_dir)
    # The system anchor directory may hold a copy.
    anchors = [
        Path('/usr/local/share/ca-certificates/formularly-local.crt'),
        Path('/etc/ssl/certs/formularly-local.pem'),
    ]
    for anchor in anchors:
        try:
            if anchor.exists() and hashlib.sha256(pem_to_der(anchor.read_bytes())).hexdigest() == info['sha256'].lower():
                return True, 'certificate found in the system anchor %s' % anchor
        except Exception:
            continue
    return False, 'not found in an NSS database or system anchor; browser trust is not installed'


def trust_instructions(cert_pem: Path | None = None, der: Path | None = None) -> list[str]:
    cert_pem = str(cert_pem or (DEFAULT_DIR / CERT_FILE))
    der = str(der or (DEFAULT_DIR / DER_FILE))
    if sys.platform == 'win32':
        return [
            'Run: python scripts\\office\\office_cert.py trust',
            'or: certutil -user -addstore Root "%s"' % der,
            'When Windows shows the security warning, choose Yes.',
            'Restart Word and PowerPoint (and the browser) afterwards.',
        ]
    if sys.platform == 'darwin':
        return [
            'Run: python3 scripts/office/office_cert.py trust',
            'or: security add-trusted-cert -r trustRoot -k ~/Library/Keychains/login.keychain-db "%s"' % cert_pem,
            'Enter your login keychain password when macOS asks.',
            'Restart Word and PowerPoint (and the browser) afterwards.',
        ]
    return [
        'Run: python3 scripts/office/office_cert.py trust',
        'This adds the certificate to the NSS database used by Chromium, Chrome and Edge.',
        'For system tools run: sudo cp "%s" /usr/local/share/ca-certificates/formularly-local.crt && sudo update-ca-certificates' % cert_pem,
        'Restart the browser afterwards.',
    ]


def trust_cert(cert_path: Path | None = None, name: str = COMMON_NAME, system: bool = False) -> tuple[int, str]:
    cert_path = Path(cert_path or (DEFAULT_DIR / CERT_FILE))
    der_path = cert_path.with_suffix('.cer')
    if not cert_path.exists():
        return 1, 'certificate file not found: %s (run "ensure" first)' % cert_path
    if not der_path.exists():
        der_path.write_bytes(read_cert_info(cert_path)['der'])
    info = read_cert_info(cert_path)
    if sys.platform == 'win32':
        rc, out, err = _run(['certutil', '-user', '-addstore', 'Root', str(der_path)])
        detail = (out.strip() or err.strip())
        if rc == 0 and 'added to store' in detail.lower():
            return 0, 'Added to CurrentUser\\Root: %s' % info['sha1']
        return (0 if rc == 0 else 1), detail or 'certutil exited with %d' % rc
    if sys.platform == 'darwin':
        keychain = _login_keychain()
        rc, out, err = _run(['security', 'add-trusted-cert', '-r', 'trustRoot', '-k', str(keychain), str(cert_path)])
        if rc == 0:
            return 0, 'Trusted for the user in %s' % keychain
        return 1, (err.strip() or out.strip() or 'security add-trusted-cert failed with exit %d' % rc)
    # Linux: NSS database for Chrome/Chromium/Edge, optional system anchors as root.
    if system:
        if not hasattr(os, 'geteuid') or os.geteuid() != 0:
            return 1, ('system trust needs root; run: sudo cp "%s" /usr/local/share/ca-certificates/formularly-local.crt '
                       '&& sudo update-ca-certificates' % cert_path)
        if shutil.which('update-ca-certificates'):
            shutil.copyfile(cert_path, '/usr/local/share/ca-certificates/formularly-local.crt')
            rc, out, err = _run(['update-ca-certificates'])
            return (0 if rc == 0 else 1), (out.strip() or err.strip() or 'update-ca-certificates exited with %d' % rc)
        return 1, 'no supported system certificate updater was found'
    if not shutil.which('certutil'):
        return 2, ('NSS certutil is not installed (package libnss3-tools). Install it and rerun this command, '
                   'or import %s in the browser certificate settings.' % cert_path)
    nss_dir = Path.home() / '.pki' / 'nssdb'
    nss_dir.mkdir(parents=True, exist_ok=True)
    if not (nss_dir / 'cert9.db').exists():
        rc, out, err = _run(['certutil', '-N', '-d', 'sql:%s' % nss_dir, '--empty-password'])
        if rc != 0:
            return 1, 'could not create the NSS database in %s: %s' % (nss_dir, err.strip() or out.strip())
    rc, out, err = _run(['certutil', '-A', '-d', 'sql:%s' % nss_dir, '-n', name, '-t', 'C,,', '-i', str(cert_path)])
    if rc == 0:
        return 0, 'Added to the NSS database %s as "%s"' % (nss_dir, name)
    return 1, (err.strip() or out.strip() or 'certutil -A failed with exit %d' % rc)


def untrust_cert(cert_path: Path | None = None, name: str = COMMON_NAME) -> tuple[int, str]:
    cert_path = Path(cert_path or (DEFAULT_DIR / CERT_FILE))
    if not cert_path.exists():
        return 1, 'certificate file not found: %s' % cert_path
    info = read_cert_info(cert_path)
    if sys.platform == 'win32':
        rc, out, err = _run(['certutil', '-user', '-delstore', 'Root', info['sha1']])
        return (0 if rc == 0 else 1), (out.strip() or err.strip() or 'certutil exited with %d' % rc)
    if sys.platform == 'darwin':
        keychain = _login_keychain()
        rc, out, err = _run(['security', 'delete-certificate', '-Z', info['sha1'], str(keychain)])
        return (0 if rc == 0 else 1), (out.strip() or err.strip() or 'security delete-certificate exited with %d' % rc)
    if shutil.which('certutil'):
        nss_dir = Path.home() / '.pki' / 'nssdb'
        if (nss_dir / 'cert9.db').exists():
            rc, out, err = _run(['certutil', '-D', '-d', 'sql:%s' % nss_dir, '-n', name])
            if rc == 0:
                return 0, 'Removed "%s" from the NSS database %s' % (name, nss_dir)
            return 1, (err.strip() or out.strip() or 'certutil -D failed with exit %d' % rc)
    anchor = Path('/usr/local/share/ca-certificates/formularly-local.crt')
    if anchor.exists():
        if hasattr(os, 'geteuid') and os.geteuid() == 0:
            anchor.unlink()
            return 0, 'Removed system anchor %s' % anchor
        return 1, 'system anchor present; remove it with: sudo rm "%s" && sudo update-ca-certificates' % anchor
    return 1, 'no trusted copy was found to remove'


# --- verification ---------------------------------------------------------------


def _handshake_check(cert_path: Path, key_path: Path, server_hostname: str) -> tuple[bool, str]:
    """Run a real TLS handshake against a throwaway listener using the key pair."""
    try:
        server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    except Exception as exc:
        return False, 'load_cert_chain failed: %s' % exc
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(('127.0.0.1', 0))
    listener.listen(1)
    listener.settimeout(10)
    port = listener.getsockname()[1]
    outcome = {'ok': False, 'detail': 'handshake did not run'}

    def serve() -> None:
        try:
            conn, _ = listener.accept()
            conn.settimeout(10)
            with server_ctx.wrap_socket(conn, server_side=True) as tls:
                tls.recv(16)
                tls.sendall(b'ok')
        except Exception as exc:  # the client side handles this below
            outcome['detail'] = 'server side: %s' % exc

    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    try:
        client_ctx = ssl.create_default_context(cafile=str(cert_path))
        with socket.create_connection(('127.0.0.1', port), timeout=10) as raw:
            with client_ctx.wrap_socket(raw, server_hostname=server_hostname) as tls:
                tls.sendall(b'ping')
                reply = tls.recv(16)
                if reply == b'ok':
                    outcome['ok'] = True
                    outcome['detail'] = 'verified certificate and hostname %s' % server_hostname
                else:
                    outcome['detail'] = 'unexpected reply from test listener'
    except Exception as exc:
        outcome['detail'] = 'client side: %s' % exc
    finally:
        try:
            listener.close()
        except OSError:
            pass
        worker.join(timeout=5)
    return outcome['ok'], outcome['detail']


def verify_cert(cert_path: Path | None = None, key_path: Path | None = None) -> list[dict]:
    cert_path = Path(cert_path or (DEFAULT_DIR / CERT_FILE))
    key_path = Path(key_path or (DEFAULT_DIR / KEY_FILE))
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({'name': name, 'ok': bool(ok), 'detail': detail})

    if not cert_path.exists():
        add('certificate file', False, 'missing: %s' % cert_path)
        return checks
    if not key_path.exists():
        add('private key file', False, 'missing: %s' % key_path)
        return checks
    add('certificate file', True, str(cert_path))
    add('private key file', True, str(key_path))
    try:
        info = read_cert_info(cert_path)
        add('certificate parsing', True, 'SHA-256 %s' % info['sha256'])
    except Exception as exc:
        add('certificate parsing', False, str(exc))
        return checks
    add('subject alternative names', 'localhost' in info['dns_names'] and '127.0.0.1' in info['ip_addresses'],
        'DNS: %s | IP: %s' % (', '.join(info['dns_names']) or '(none)', ', '.join(info['ip_addresses']) or '(none)'))
    add('validity', info['days_left'] > 0, 'expires in %d days' % info['days_left'])
    add('key size', info['key_bits'] >= 2048, '%d-bit RSA' % info['key_bits'])
    profile_ok, profile_detail = certificate_profile(info)
    add('certificate profile', profile_ok, profile_detail)
    duplicates = duplicate_extensions(cert_path)
    add('no duplicate extensions', not duplicates,
        'duplicate: %s' % ', '.join(duplicates) if duplicates
        else '%d unique extensions' % len(_tbs_extension_records(info['der'])))
    try:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
        add('certificate and key match', True, 'load_cert_chain accepted the pair')
    except Exception as exc:
        add('certificate and key match', False, str(exc))
        return checks
    ok, detail = _handshake_check(cert_path, key_path, 'localhost')
    add('TLS handshake for localhost', ok, detail)
    ok, detail = _handshake_check(cert_path, key_path, '127.0.0.1')
    add('TLS handshake for 127.0.0.1', ok, detail)
    ok, _detail = _handshake_check(cert_path, key_path, 'not-the-local-host.invalid')
    add('TLS rejects another hostname', not ok, 'a mismatching hostname is refused as expected')
    return checks


# --- ensure ---------------------------------------------------------------------


def _openssl_config(hostnames, ips) -> str:
    """Return a private OpenSSL configuration valid for OpenSSL 1.1.1 and 3.x.

    OpenSSL 1.1.1 requires a [req] section with distinguished_name even when
    -subj is passed, and reads the extension section from the same file when
    -config and -extensions are used.
    """
    san = ', '.join(['DNS:%s' % h for h in hostnames] + ['IP:%s' % ip for ip in ips])
    return '\n'.join([
        '[req]',
        'distinguished_name = formularly_dn',
        'prompt = no',
        'x509_extensions = formularly_ext',
        '',
        '[formularly_dn]',
        'CN = %s' % COMMON_NAME,
        'O = %s' % ORG_NAME,
        '',
        '[formularly_ext]',
        'basicConstraints = critical,CA:FALSE',
        'keyUsage = critical,digitalSignature,keyEncipherment',
        'extendedKeyUsage = serverAuth',
        'subjectAltName = %s' % san,
        'subjectKeyIdentifier = hash',
        'authorityKeyIdentifier = keyid:always',
        '',
    ])


def _openssl_generate(cert: Path, key: Path, der: Path, hostnames, ips, days: int, bits: int) -> None:
    folder = cert.parent
    folder.mkdir(parents=True, exist_ok=True)
    token = secrets.token_hex(6)
    config = folder / ('.openssl-%s.cnf' % token)
    key_tmp = folder / ('.key-%s.pem' % token)
    cert_tmp = folder / ('.cert-%s.pem' % token)
    try:
        config.write_text(_openssl_config(hostnames, ips), encoding='ascii', newline='\n')
        cmd = [
            'openssl', 'req', '-x509', '-newkey', 'rsa:%d' % bits, '-sha256', '-nodes',
            '-days', str(days), '-config', str(config), '-extensions', 'formularly_ext',
            '-subj', '/CN=%s/O=%s' % (COMMON_NAME, ORG_NAME),
            '-keyout', str(key_tmp), '-out', str(cert_tmp),
        ]
        rc, out, err = _run(cmd, timeout=120)
        if rc != 0:
            raise RuntimeError(err.strip() or out.strip() or 'openssl exited with %d' % rc)
        cert_pem = cert_tmp.read_text(encoding='ascii')
        der_bytes = pem_to_der(cert_pem.encode('ascii'))
        duplicates = duplicate_extensions(der_bytes)
        if duplicates:
            raise RuntimeError('openssl produced duplicate extensions: %s' % ', '.join(duplicates))
        info = read_cert_info(der_bytes)
        if 'localhost' not in info['dns_names'] or '127.0.0.1' not in info['ip_addresses']:
            raise RuntimeError('openssl produced a certificate with unexpected subject alternative names')
        profile_ok, profile_detail = certificate_profile(info)
        if not profile_ok:
            raise RuntimeError('openssl produced an unexpected certificate profile: %s' % profile_detail)
        try:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(certfile=str(cert_tmp), keyfile=str(key_tmp))
        except Exception as exc:
            raise RuntimeError('openssl produced an unusable key pair: %s' % exc) from exc
        os.replace(cert_tmp, cert)
        os.replace(key_tmp, key)
        der.write_bytes(der_bytes)
    finally:
        for leftover in (config, key_tmp, cert_tmp):
            try:
                leftover.unlink()
            except OSError:
                pass


def ensure_cert(out_dir: Path | str | None = None, days: int = 397, bits: int = 2048,
                backend: str = 'auto', force: bool = False,
                hostnames=DEFAULT_HOSTNAMES, ips=DEFAULT_IPS) -> dict:
    """Create the certificate files or reuse a valid existing pair."""
    out = Path(out_dir) if out_dir else default_cert_dir()
    out.mkdir(parents=True, exist_ok=True)
    cert = out / CERT_FILE
    key = out / KEY_FILE
    der = out / DER_FILE
    generated = False
    used_backend = 'reused'
    reusable = False
    if not force and cert.exists() and key.exists():
        try:
            info = read_cert_info(cert)
            ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(certfile=str(cert), keyfile=str(key))
            reusable = (info['days_left'] > MIN_VALID_DAYS
                        and 'localhost' in info['dns_names']
                        and '127.0.0.1' in info['ip_addresses']
                        and not duplicate_extensions(cert)
                        and certificate_profile(info)[0])
        except Exception:
            reusable = False
    if not reusable:
        if backend in ('auto', 'openssl') and shutil.which('openssl'):
            try:
                _openssl_generate(cert, key, der, hostnames, ips, days, bits)
                used_backend = 'openssl'
                generated = True
            except Exception:
                if backend == 'openssl':
                    raise
        if not generated:
            cert_pem, key_pem, cert_der = generate_self_signed(hostnames, ips, days, bits)
            cert.write_text(cert_pem, encoding='ascii', newline='\n')
            key.write_text(key_pem, encoding='ascii', newline='\n')
            der.write_bytes(cert_der)
            used_backend = 'python'
            generated = True
        try:
            os.chmod(key, 0o600)
        except OSError:
            pass
    info = read_cert_info(cert)
    if not der.exists() or pem_to_der(der.read_bytes()) != info['der']:
        der.write_bytes(info['der'])
    return {
        'cert': str(cert), 'key': str(key), 'der': str(der),
        'generated': generated, 'backend': used_backend,
        'sha1': info['sha1'], 'sha256': info['sha256'],
        'days_left': info['days_left'], 'not_after': info['not_after'],
        'dns_names': info['dns_names'], 'ip_addresses': info['ip_addresses'],
        'ca': info['ca'],
        'basic_constraints': info['basic_constraints'],
        'basic_constraints_critical': info['basic_constraints_critical'],
        'key_usage': info['key_usage'],
        'key_usage_critical': info['key_usage_critical'],
        'extended_key_usage': info['extended_key_usage'],
        'server_auth': info['server_auth'],
        'key_bits': info['key_bits'],
        'trusted': is_trusted(cert)[0],
    }


# --- command line ---------------------------------------------------------------


def _status_dict(cert_path: Path, key_path: Path) -> dict:
    result: dict = {'platform': sys.platform, 'cert': str(cert_path), 'key': str(key_path)}
    if not cert_path.exists():
        result['present'] = False
        return result
    result['present'] = True
    result.update(read_cert_info(cert_path))
    result.pop('der', None)
    trusted, detail = is_trusted(cert_path)
    result['trusted'] = trusted
    result['trust_detail'] = detail
    result['key_present'] = key_path.exists()
    return result


def _format_status(status: dict) -> str:
    lines = ['Formularly local HTTPS certificate', 'Platform: %s' % status.get('platform')]
    if not status.get('present'):
        lines.append('Certificate: not created yet (%s)' % status.get('cert'))
        lines.extend('  ' + line for line in trust_instructions())
        return '\n'.join(lines)
    lines.append('Certificate: %s' % status['cert'])
    lines.append('Private key: %s (%s)' % (status['key'], 'present' if status.get('key_present') else 'missing'))
    lines.append('SHA-256: %s' % status['sha256'])
    lines.append('SHA-1: %s' % status['sha1'])
    lines.append('Key: %d-bit RSA | CA flag: %s' % (status['key_bits'], 'yes' if status['ca'] else 'no'))
    lines.append('Names: DNS %s | IP %s' % (', '.join(status['dns_names']) or '(none)',
                                             ', '.join(status['ip_addresses']) or '(none)'))
    lines.append('Expires in %d days' % status['days_left'])
    trusted = status.get('trusted')
    label = 'unknown' if trusted is None else ('yes' if trusted else 'no')
    lines.append('Trusted for this user: %s (%s)' % (label, status.get('trust_detail', '')))
    if trusted is not True:
        cert_file = Path(status['cert'])
        lines.append('Next:')
        lines.extend('  ' + line for line in trust_instructions(cert_file, cert_file.with_suffix('.cer')))
    return '\n'.join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='office_cert.py', description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='command')
    for name in ('ensure', 'status', 'verify', 'trust', 'untrust', 'export'):
        cmd = sub.add_parser(name)
        cmd.add_argument('--dir', default=None, help='certificate directory (default: the per-user certificate folder)')
        cmd.add_argument('--json', action='store_true', help='print machine-readable JSON')
        if name in ('ensure', 'verify', 'trust'):
            cmd.add_argument('--cert', default=None, help='certificate PEM path')
            cmd.add_argument('--key', default=None, help='private key PEM path')
        if name == 'ensure':
            cmd.add_argument('--days', type=int, default=397, help='validity in days')
            cmd.add_argument('--bits', type=int, default=2048, help='RSA key size')
            cmd.add_argument('--backend', choices=('auto', 'openssl', 'python'), default='auto')
            cmd.add_argument('--force', action='store_true', help='replace an existing certificate')
        if name == 'trust':
            cmd.add_argument('--system', action='store_true', help='also install in the system store on Linux (root)')
    args = parser.parse_args(argv)
    command = args.command or 'status'
    out_dir = Path(args.dir) if args.dir else default_cert_dir()
    cert_path = Path(getattr(args, 'cert', None) or (out_dir / CERT_FILE))
    key_path = Path(getattr(args, 'key', None) or (out_dir / KEY_FILE))
    if command == 'ensure':
        result = ensure_cert(out_dir if not getattr(args, 'cert', None) else cert_path.parent,
                             days=args.days, bits=args.bits, backend=args.backend, force=args.force)
        if args.json:
            print(json.dumps(result, indent=2, sort_keys=True))
        else:
            if result['generated']:
                print('Created certificate (%s backend)' % result['backend'])
            else:
                print('Reused existing certificate')
            print('  certificate: %s' % result['cert'])
            print('  private key: %s' % result['key'])
            print('  DER copy:    %s' % result['der'])
            print('  SHA-256:     %s' % result['sha256'])
            print('  expires in   %d days' % result['days_left'])
            if result.get('trusted') is not True:
                print('The certificate is not trusted for this user yet.')
                for line in trust_instructions(Path(result['cert']), Path(result['der'])):
                    print('  ' + line)
        return 0
    if command == 'status':
        status = _status_dict(cert_path, key_path)
        if args.json:
            print(json.dumps(status, indent=2, sort_keys=True, default=str))
        else:
            print(_format_status(status))
        return 0
    if command == 'verify':
        checks = verify_cert(cert_path, key_path)
        if args.json:
            print(json.dumps({'ok': all(c['ok'] for c in checks), 'checks': checks}, indent=2))
        else:
            for check in checks:
                print('[%s] %-34s %s' % ('PASS' if check['ok'] else 'FAIL', check['name'], check['detail']))
            print('%d checks, %d failed' % (len(checks), sum(1 for c in checks if not c['ok'])))
        return 0 if all(c['ok'] for c in checks) else 1
    if command == 'trust':
        rc, detail = trust_cert(cert_path, system=getattr(args, 'system', False))
        if args.json:
            print(json.dumps({'ok': rc == 0, 'detail': detail}, indent=2))
        else:
            print(('[OK] ' if rc == 0 else '[ERROR] ') + detail)
            if rc != 0:
                for line in trust_instructions(cert_path):
                    print('  ' + line)
        return rc
    if command == 'untrust':
        rc, detail = untrust_cert(cert_path)
        if args.json:
            print(json.dumps({'ok': rc == 0, 'detail': detail}, indent=2))
        else:
            print(('[OK] ' if rc == 0 else '[ERROR] ') + detail)
        return rc
    if command == 'export':
        der_path = cert_path.with_suffix('.cer')
        if not cert_path.exists():
            print('certificate file not found: %s' % cert_path, file=sys.stderr)
            return 1
        if not der_path.exists():
            der_path.write_bytes(read_cert_info(cert_path)['der'])
        print(str(der_path) if args.json is False else json.dumps({'der': str(der_path), 'pem': str(cert_path)}))
        return 0
    parser.print_help()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
