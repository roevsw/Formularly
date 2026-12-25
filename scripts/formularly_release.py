#!/usr/bin/env python3
"""Checksums, provenance manifests and signature verification for Formularly releases.

The module uses only the Python standard library so it runs unchanged on Windows,
macOS and Linux.  It never requires external programs for the checksum, manifest
or structural signature checks; when ``gpg``, ``minisign``, ``osslsigncode`` or
``codesign`` are installed they are used for full trust-chain verification.

Commands
--------
checksums DIR
    Write ``SHA256SUMS`` and ``SHA512SUMS`` in GNU coreutils format.
manifest DIR
    Write ``RELEASE.json`` describing every release file and its signatures.
verify DIR
    Verify checksum files, detached signatures, embedded signatures and the
    provenance manifest, printing a report and returning a non-zero exit code
    when anything required is missing or wrong.
inspect FILE
    Show the embedded signature details of one executable, bundle or package.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import fnmatch
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Sequence

TOOL_VERSION = "1.0.0"
SCHEMA = "formularly-release-manifest/1"
PRODUCT = "Formularly"
DEFAULT_PRODUCT_VERSION = "0.4.1.0"

CHECKSUM_ALGORITHMS = ("sha256", "sha512")
CHECKSUM_FILENAMES = {"sha256": "SHA256SUMS", "sha512": "SHA512SUMS"}
_METADATA_LOWER = frozenset({
    "sha256sums",
    "sha512sums",
    "release.json",
    ".ds_store",
    "thumbs.db",
    "desktop.ini",
})
_SIGNATURE_SUFFIXES = (".asc", ".sig", ".minisig")

_CHUNK = 1024 * 1024
_CHECKSUM_LINE = re.compile(r"^([0-9A-Fa-f]+) ([ *])(.+)$")
_SAFE_SEGMENT = re.compile(r"^[^/\\\x00]+$")

_PE_MACHINES = {
    0x014C: "x86",
    0x8664: "x64",
    0x01C0: "arm",
    0x01C4: "armv7",
    0xAA64: "arm64",
    0x0200: "ia64",
}

_CPU_TYPES = {
    7: "x86",
    0x01000007: "x64",
    12: "arm",
    0x0100000C: "arm64",
    18: "ppc",
    0x01000012: "ppc64",
}

_DIGEST_OIDS = {
    "1.3.14.3.2.26": "sha1",
    "2.16.840.1.101.3.4.2.1": "sha256",
    "2.16.840.1.101.3.4.2.2": "sha384",
    "2.16.840.1.101.3.4.2.3": "sha512",
    "1.2.840.113549.2.5": "md5",
}

_ATTR_OIDS = {
    "2.5.4.3": "CN",
    "2.5.4.5": "serialNumber",
    "2.5.4.6": "C",
    "2.5.4.7": "L",
    "2.5.4.8": "ST",
    "2.5.4.9": "street",
    "2.5.4.10": "O",
    "2.5.4.11": "OU",
    "1.2.840.113549.1.9.1": "emailAddress",
    "0.9.2342.19200300.100.1.25": "DC",
}

OID_SIGNED_DATA = "1.2.840.113549.1.7.2"
OID_SPC_INDIRECT_DATA = "1.3.6.1.4.1.311.2.1.4"


class ReleaseError(RuntimeError):
    """Raised when a release operation cannot be completed."""


# ---------------------------------------------------------------------------
# Small utilities


def _configure_stdio() -> None:
    """Use UTF-8 output even on consoles that default to a legacy code page."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _utc_now_iso() -> str:
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch:
        try:
            when = _dt.datetime.fromtimestamp(int(epoch), tz=_dt.timezone.utc)
            return when.strftime("%Y-%m-%dT%H:%M:%SZ")
        except (ValueError, OverflowError, OSError):
            pass
    return _dt.datetime.now(tz=_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def hash_file(path: Path, algorithm: str) -> str:
    digest = hashlib.new(algorithm)
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(_CHUNK)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _validate_relative_name(name: str) -> None:
    if not name or any(ch in name for ch in ("\x00", "\n", "\r")):
        raise ReleaseError("empty or invalid file name in manifest")
    if "\\" in name:
        raise ReleaseError(f"file name must use forward slashes: {name!r}")
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise ReleaseError(f"absolute path is not allowed: {name!r}")
    for part in name.split("/"):
        if part in ("", ".", "..") or not _SAFE_SEGMENT.match(part):
            raise ReleaseError(f"unsafe path component in file name: {name!r}")


def _is_metadata_name(name: str, rel_posix: str, excludes: Sequence[str]) -> bool:
    low = name.lower()
    if low in _METADATA_LOWER:
        return True
    if low.endswith(_SIGNATURE_SUFFIXES):
        return True
    for pattern in excludes:
        target = rel_posix if "/" in pattern else name
        if fnmatch.fnmatchcase(target, pattern) or fnmatch.fnmatchcase(rel_posix, pattern):
            return True
    return False


def iter_artifacts(dist: Path, excludes: Sequence[str] = ()) -> list[tuple[str, Path]]:
    """Return ``(relative_posix_name, absolute_path)`` for release files."""
    dist = Path(dist)
    if not dist.is_dir():
        raise ReleaseError(f"release directory not found: {dist}")
    items: list[tuple[str, Path]] = []
    for root, dirs, files in os.walk(dist, followlinks=False):
        dirs.sort()
        files.sort()
        root_path = Path(root)
        for filename in files:
            path = root_path / filename
            if path.is_symlink() or not path.is_file():
                continue
            rel = path.relative_to(dist).as_posix()
            if _is_metadata_name(filename, rel, excludes):
                continue
            items.append((rel, path))
    items.sort(key=lambda item: item[0])
    return items


# ---------------------------------------------------------------------------
# Checksums (GNU coreutils format)


def write_checksums(
    dist: Path,
    algorithms: Sequence[str] = CHECKSUM_ALGORITHMS,
    excludes: Sequence[str] = (),
) -> dict[str, Path]:
    dist = Path(dist)
    artifacts = iter_artifacts(dist, excludes)
    if not artifacts:
        raise ReleaseError(f"no release files to checksum in {dist}")
    for rel, _ in artifacts:
        _validate_relative_name(rel)
    written: dict[str, Path] = {}
    for algorithm in algorithms:
        if algorithm not in CHECKSUM_FILENAMES:
            raise ReleaseError(f"unsupported checksum algorithm: {algorithm}")
        lines = [
            f"{hash_file(path, algorithm)}  {rel}"
            for rel, path in artifacts
        ]
        target = dist / CHECKSUM_FILENAMES[algorithm]
        target.write_bytes(("\n".join(lines) + "\n").encode("utf-8", "surrogateescape"))
        written[algorithm] = target
    return written


def parse_checksum_file(
    path: Path, algorithm: str
) -> tuple[list[tuple[str, str]], list[str]]:
    """Parse a GNU-format checksum file into ``(name, hexdigest)`` entries."""
    expected = hashlib.new(algorithm).digest_size * 2
    text = Path(path).read_bytes().decode("utf-8", "surrogateescape")
    entries: list[tuple[str, str]] = []
    problems: list[str] = []
    seen: set[str] = set()
    for lineno, raw in enumerate(text.splitlines(), 1):
        if not raw.strip():
            problems.append(f"{Path(path).name}:{lineno}: blank line")
            continue
        if raw.startswith("\\"):
            problems.append(
                f"{Path(path).name}:{lineno}: escaped file names are not supported"
            )
            continue
        match = _CHECKSUM_LINE.match(raw)
        if match is None:
            problems.append(f"{Path(path).name}:{lineno}: malformed checksum line")
            continue
        digest, _mode, name = match.group(1), match.group(2), match.group(3)
        if len(digest) != expected:
            problems.append(
                f"{Path(path).name}:{lineno}: {algorithm} digest has the wrong length"
            )
            continue
        try:
            _validate_relative_name(name)
        except ReleaseError as exc:
            problems.append(f"{Path(path).name}:{lineno}: {exc}")
            continue
        if name in seen:
            problems.append(f"{Path(path).name}:{lineno}: duplicate entry for {name}")
            continue
        seen.add(name)
        entries.append((name, digest.lower()))
    return entries, problems


def verify_checksum_file(
    dist: Path,
    sums_path: Path,
    algorithm: str,
    artifacts: Iterable[tuple[str, Path]],
    allow_extra: bool = False,
) -> dict[str, Any]:
    dist = Path(dist)
    entries, problems = parse_checksum_file(sums_path, algorithm)
    listed: set[str] = set()
    verified = 0
    mismatches: list[dict[str, str]] = []
    missing: list[str] = []
    for name, expected in entries:
        listed.add(name)
        target = dist / PurePosixPath(name)
        if not target.is_file() or target.is_symlink():
            missing.append(name)
            continue
        actual = hash_file(target, algorithm)
        if actual != expected:
            mismatches.append({"name": name, "expected": expected, "actual": actual})
        else:
            verified += 1
    artifact_names = [rel for rel, _ in artifacts]
    extras = [rel for rel in artifact_names if rel not in listed]
    if allow_extra:
        extras = []
    ok = not problems and not mismatches and not missing and not extras and verified > 0
    return {
        "ok": ok,
        "file": Path(sums_path).name,
        "algorithm": algorithm,
        "entries": len(entries),
        "verified": verified,
        "problems": problems,
        "mismatches": mismatches,
        "missing": missing,
        "extras": extras,
        "listed": sorted(listed),
    }


def _summarise_checksum_result(result: dict[str, Any]) -> str:
    chunks: list[str] = []
    if result["verified"]:
        chunks.append(f"{result['verified']} file(s) verified")
    if result["mismatches"]:
        chunks.append(
            "mismatch: " + ", ".join(m["name"] for m in result["mismatches"])
        )
    if result["missing"]:
        chunks.append("missing: " + ", ".join(result["missing"]))
    if result["extras"]:
        chunks.append("not listed: " + ", ".join(result["extras"]))
    if result["problems"]:
        chunks.append(f"{len(result['problems'])} malformed line(s)")
    return "; ".join(chunks) if chunks else "no entries"


# ---------------------------------------------------------------------------
# Minimal DER parser for PKCS#7 / X.509 inspection


class DerError(ValueError):
    """Raised when DER data is malformed or unsupported."""


@dataclass
class DerNode:
    cls: int
    constructed: bool
    tag: int
    raw: bytes
    content: bytes
    children: list["DerNode"] = field(default_factory=list)


def _parse_der_at(data: bytes, offset: int, end: int) -> tuple[DerNode, int]:
    if offset >= end:
        raise DerError("unexpected end of DER data")
    start = offset
    first = data[offset]
    offset += 1
    cls = first >> 6
    constructed = bool(first & 0x20)
    tag = first & 0x1F
    if tag == 0x1F:
        tag = 0
        while True:
            if offset >= end:
                raise DerError("truncated high-tag-number form")
            byte = data[offset]
            offset += 1
            tag = (tag << 7) | (byte & 0x7F)
            if not byte & 0x80:
                break
            if tag > (1 << 30):
                raise DerError("tag number too large")
    if offset >= end:
        raise DerError("truncated DER length")
    length_byte = data[offset]
    offset += 1
    if length_byte < 0x80:
        length = length_byte
    elif length_byte == 0x80:
        raise DerError("indefinite lengths are not valid DER")
    else:
        count = length_byte & 0x7F
        if count == 0 or count > 8 or offset + count > end:
            raise DerError("invalid DER length")
        length = int.from_bytes(data[offset : offset + count], "big")
        offset += count
    content_start = offset
    content_end = content_start + length
    if content_end > end:
        raise DerError("DER length exceeds available data")
    children: list[DerNode] = []
    if constructed:
        position = content_start
        while position < content_end:
            child, position = _parse_der_at(data, position, content_end)
            children.append(child)
        if position != content_end:
            raise DerError("misaligned DER children")
    return (
        DerNode(
            cls=cls,
            constructed=constructed,
            tag=tag,
            raw=data[start:content_end],
            content=data[content_start:content_end],
            children=children,
        ),
        content_end,
    )


def parse_der(data: bytes) -> DerNode:
    if not data:
        raise DerError("empty DER input")
    node, end = _parse_der_at(data, 0, len(data))
    trailing = data[end:]
    if trailing and trailing.strip(b"\x00"):
        raise DerError("trailing bytes after DER structure")
    return node


def der_oid(node: DerNode) -> str:
    if node.cls != 0 or node.tag != 6:
        raise DerError("expected OBJECT IDENTIFIER")
    content = node.content
    if not content:
        raise DerError("empty OBJECT IDENTIFIER")
    numbers: list[int] = []
    value = 0
    in_component = False
    for byte in content:
        value = (value << 7) | (byte & 0x7F)
        in_component = True
        if not byte & 0x80:
            numbers.append(value)
            value = 0
            in_component = False
    if in_component:
        raise DerError("truncated OBJECT IDENTIFIER")
    first = numbers[0]
    if first < 40:
        head = [0, first]
    elif first < 80:
        head = [1, first - 40]
    else:
        head = [2, first - 80]
    return ".".join(str(part) for part in head + numbers[1:])


def der_integer(node: DerNode) -> int:
    if node.cls != 0 or node.tag != 2 or not node.content:
        raise DerError("expected INTEGER")
    return int.from_bytes(node.content, "big", signed=True)


def der_octets(node: DerNode) -> bytes:
    if node.cls != 0 or node.tag != 4:
        raise DerError("expected OCTET STRING")
    return node.content


def _decode_asn1_string(node: DerNode) -> str:
    if node.tag == 30:
        return node.content.decode("utf-16-be", "replace")
    if node.tag == 28:
        return node.content.decode("utf-32-be", "replace")
    if node.tag == 20:
        return node.content.decode("latin-1", "replace")
    return node.content.decode("utf-8", "replace")


def der_name(node: DerNode) -> str:
    parts: list[str] = []
    for rdn in node.children:
        for attribute in rdn.children:
            if len(attribute.children) >= 2 and attribute.children[0].cls == 0:
                if attribute.children[0].tag != 6:
                    continue
                oid = der_oid(attribute.children[0])
                label = _ATTR_OIDS.get(oid, oid)
                parts.append(f"{label}={_decode_asn1_string(attribute.children[1])}")
    return ", ".join(parts)


def der_time(node: DerNode) -> str:
    text = node.content.decode("ascii", "replace")
    if node.tag == 23:
        match = re.match(r"^(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})?Z$", text)
        if not match:
            return text
        year2 = int(match.group(1))
        year = 2000 + year2 if year2 < 50 else 1900 + year2
        month, day, hour, minute = (int(match.group(i)) for i in range(2, 6))
        second = int(match.group(6) or 0)
        return f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}Z"
    if node.tag == 24:
        match = re.match(
            r"^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})?(?:\.\d+)?Z$", text
        )
        if not match:
            return text
        year, month, day, hour, minute = (int(match.group(i)) for i in range(1, 6))
        second = int(match.group(6) or 0)
        return f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}Z"
    return text


def parse_certificate(node: DerNode) -> dict[str, Any]:
    if node.cls != 0 or node.tag != 16 or len(node.children) < 3:
        raise DerError("expected X.509 Certificate")
    tbs = node.children[0]
    children = tbs.children
    index = 1 if children and children[0].cls == 2 and children[0].tag == 0 else 0
    if len(children) < index + 5:
        raise DerError("truncated TBSCertificate")
    serial = der_integer(children[index])
    if serial < 0:
        serial &= (1 << (len(children[index].content) * 8)) - 1
    issuer = der_name(children[index + 2])
    validity = children[index + 3]
    if len(validity.children) < 2:
        raise DerError("truncated Validity")
    not_before = der_time(validity.children[0])
    not_after = der_time(validity.children[1])
    subject = der_name(children[index + 4])
    return {
        "subject": subject,
        "issuer": issuer,
        "serial": format(serial, "X"),
        "not_before": not_before,
        "not_after": not_after,
        "sha256": hashlib.sha256(node.raw).hexdigest(),
    }


def parse_pkcs7(blob: bytes) -> dict[str, Any]:
    """Extract the digest and certificates from an Authenticode PKCS#7 blob."""
    root = parse_der(blob)
    if root.cls != 0 or root.tag != 16 or len(root.children) < 2:
        raise DerError("expected ContentInfo sequence")
    content_type = der_oid(root.children[0])
    if content_type != OID_SIGNED_DATA:
        raise DerError(f"unexpected PKCS#7 content type {content_type}")
    explicit_content = root.children[1]
    if not explicit_content.children:
        raise DerError("missing SignedData content")
    signed_data = explicit_content.children[0]
    if signed_data.cls != 0 or signed_data.tag != 16 or len(signed_data.children) < 4:
        raise DerError("malformed SignedData")
    encap = signed_data.children[2]
    if encap.cls != 0 or encap.tag != 16 or not encap.children:
        raise DerError("malformed EncapsulatedContentInfo")
    encap_type = der_oid(encap.children[0])
    digest_algorithm: str | None = None
    digest_hex: str | None = None
    if encap_type == OID_SPC_INDIRECT_DATA and len(encap.children) >= 2:
        context = encap.children[1]
        spc: DerNode | None = None
        if context.children:
            inner = context.children[0]
            if inner.cls == 0 and inner.tag == 4:
                # RFC 5652 wraps eContent in an OCTET STRING.
                try:
                    spc = parse_der(inner.content)
                except DerError:
                    spc = None
            elif inner.cls == 0 and inner.tag == 16:
                # Some Authenticode producers place the sequence directly in [0].
                spc = inner
        if spc is not None and spc.cls == 0 and spc.tag == 16 and len(spc.children) >= 2:
            digest_info = spc.children[1]
            if digest_info.children and digest_info.children[0].children:
                oid_node = digest_info.children[0].children[0]
                digest_algorithm = _DIGEST_OIDS.get(der_oid(oid_node))
            if len(digest_info.children) >= 2:
                digest_hex = der_octets(digest_info.children[1]).hex()
    certificates: list[dict[str, Any]] = []
    for child in signed_data.children[3:]:
        if child.cls == 2 and child.tag == 0 and child.constructed:
            for certificate in child.children:
                try:
                    certificates.append(parse_certificate(certificate))
                except DerError:
                    continue
    signer_infos = signed_data.children[-1]
    signer_count = (
        len(signer_infos.children)
        if signer_infos.cls == 0 and signer_infos.tag == 17
        else 0
    )
    return {
        "encapsulated_type": encap_type,
        "digest_algorithm": digest_algorithm,
        "digest": digest_hex,
        "certificates": certificates,
        "signer_count": signer_count,
    }


# ---------------------------------------------------------------------------
# PE / Authenticode inspection


def _authenticode_digest(
    data: bytes,
    algorithm: str,
    checksum_offset: int,
    security_entry_offset: int | None,
    certificate_offset: int,
    certificate_size: int,
) -> str:
    size = len(data)
    skips: list[tuple[int, int]] = [(checksum_offset, 4)]
    if security_entry_offset is not None:
        skips.append((security_entry_offset, 8))
    if certificate_offset and certificate_size:
        skips.append((certificate_offset, certificate_size))
    regions: list[tuple[int, int]] = []
    cursor = 0
    for start, length in sorted(skips):
        if length <= 0:
            continue
        start = max(0, min(start, size))
        end = max(start, min(start + length, size))
        if start > cursor:
            regions.append((cursor, start))
        if end > cursor:
            cursor = end
    if cursor < size:
        regions.append((cursor, size))
    digest = hashlib.new(algorithm)
    for start, end in regions:
        digest.update(data[start:end])
    return digest.hexdigest()


def inspect_pe(data: bytes) -> dict[str, Any]:
    if len(data) < 64 or data[:2] != b"MZ":
        raise ValueError("not a PE image (missing MZ header)")
    e_lfanew = struct.unpack_from("<I", data, 0x3C)[0]
    if e_lfanew + 24 > len(data) or data[e_lfanew : e_lfanew + 4] != b"PE\0\0":
        raise ValueError("not a PE image (missing PE signature)")
    coff = e_lfanew + 4
    machine = struct.unpack_from("<H", data, coff)[0]
    optional_size = struct.unpack_from("<H", data, coff + 16)[0]
    optional = coff + 20
    if optional_size < 2 or optional + optional_size > len(data):
        raise ValueError("truncated PE optional header")
    magic = struct.unpack_from("<H", data, optional)[0]
    if magic == 0x10B:
        pe32 = True
    elif magic == 0x20B:
        pe32 = False
    else:
        raise ValueError(f"unknown optional header magic 0x{magic:04x}")
    checksum_offset = optional + 64
    number_of_rva_offset = optional + (92 if pe32 else 108)
    data_directory_offset = optional + (96 if pe32 else 112)
    name = _PE_MACHINES.get(machine, f"machine-0x{machine:x}")
    result: dict[str, Any] = {
        "format": "pe",
        "arch": name,
        "signed": False,
        "authenticode": {"present": False},
    }
    if optional + optional_size < number_of_rva_offset + 4:
        return result
    number_of_rva = struct.unpack_from("<I", data, number_of_rva_offset)[0]
    security_entry_offset = data_directory_offset + 4 * 8
    if number_of_rva <= 4 or security_entry_offset + 8 > optional + optional_size:
        return result
    if security_entry_offset + 8 > len(data):
        return result
    certificate_offset, certificate_size = struct.unpack_from(
        "<II", data, security_entry_offset
    )
    if certificate_offset == 0 or certificate_size == 0:
        return result
    auth: dict[str, Any] = {
        "present": True,
        "offset": certificate_offset,
        "size": certificate_size,
        "signatures": [],
        "certificates": [],
        "errors": [],
    }
    result["authenticode"] = auth
    if certificate_offset >= len(data) or certificate_offset + 8 > len(data):
        auth["errors"].append("certificate table is outside the file")
        return result
    end = min(certificate_offset + certificate_size, len(data))
    position = certificate_offset
    guard = 0
    while position + 8 <= end and guard < 64:
        guard += 1
        length, revision, cert_type = struct.unpack_from("<IHH", data, position)
        if length < 8:
            auth["errors"].append("invalid WIN_CERTIFICATE length")
            break
        entry_end = position + length
        if entry_end > len(data):
            auth["errors"].append("truncated WIN_CERTIFICATE entry")
        blob = data[position + 8 : min(entry_end, len(data))]
        signature: dict[str, Any] = {
            "revision": f"{revision >> 8}.{revision & 0xFF}",
            "certificate_type": cert_type,
            "size": length,
        }
        if cert_type == 0x0002:
            try:
                parsed = parse_pkcs7(blob)
                signature.update(parsed)
                algorithm = parsed.get("digest_algorithm")
                embedded = parsed.get("digest")
                if algorithm and embedded:
                    computed = _authenticode_digest(
                        data,
                        algorithm,
                        checksum_offset,
                        security_entry_offset,
                        certificate_offset,
                        certificate_size,
                    )
                    signature["file_digest"] = computed
                    signature["digest_ok"] = computed == embedded
                else:
                    signature["digest_ok"] = None
                signature["valid"] = bool(
                    signature.get("digest_ok")
                    and signature.get("certificates")
                    and signature.get("signer_count", 0) > 0
                )
            except DerError as exc:
                signature["error"] = str(exc)
                signature["valid"] = False
        else:
            signature["valid"] = False
        auth["signatures"].append(signature)
        for certificate in signature.get("certificates", []):
            if certificate not in auth["certificates"]:
                auth["certificates"].append(certificate)
        advance = position + length
        aligned = advance + ((8 - (advance % 8)) % 8)
        if aligned <= position:
            break
        position = aligned
    result["signed"] = any(sig.get("valid") for sig in auth["signatures"])
    if auth["signatures"]:
        first = auth["signatures"][0]
        auth["revision"] = first.get("revision")
        auth["digest_algorithm"] = first.get("digest_algorithm")
        auth["digest_ok"] = first.get("digest_ok")
    return result


# ---------------------------------------------------------------------------
# Mach-O inspection (thin and universal binaries)


def _macho_thin(data: bytes) -> dict[str, Any]:
    if len(data) < 28:
        raise ValueError("truncated Mach-O header")
    magic_bytes = data[:4]
    if magic_bytes == b"\xce\xfa\xed\xfe":
        endian, is64 = "<", False
    elif magic_bytes == b"\xcf\xfa\xed\xfe":
        endian, is64 = "<", True
    elif magic_bytes == b"\xfe\xed\xfa\xce":
        endian, is64 = ">", False
    elif magic_bytes == b"\xfe\xed\xfa\xcf":
        endian, is64 = ">", True
    else:
        raise ValueError("not a Mach-O image")
    cputype, _cpusubtype, _filetype, ncmds, sizeofcmds = struct.unpack_from(
        f"{endian}IIIII", data, 4
    )
    arch = _CPU_TYPES.get(cputype, f"cpu-0x{cputype:x}")
    header_size = 32 if is64 else 28
    position = header_size
    limit = min(len(data), header_size + sizeofcmds)
    code_signature: dict[str, Any] | None = None
    for _ in range(ncmds):
        if position + 8 > limit:
            break
        cmd, cmdsize = struct.unpack_from(f"{endian}II", data, position)
        if cmdsize < 8 or position + cmdsize > limit:
            break
        if cmd == 0x1D and cmdsize >= 16:
            data_offset, data_size = struct.unpack_from(f"{endian}II", data, position + 8)
            info: dict[str, Any] = {
                "offset": data_offset,
                "size": data_size,
                "magic_ok": False,
            }
            if data_offset + data_size <= len(data) and data_size >= 8:
                superblob_magic, superblob_length = struct.unpack_from(
                    ">II", data, data_offset
                )
                info["magic_ok"] = superblob_magic == 0xFADE0CC0
                info["superblob_length"] = superblob_length
            code_signature = info
        position += cmdsize
    return {
        "arch": arch,
        "signed": bool(
            code_signature
            and code_signature.get("magic_ok")
            and code_signature.get("size", 0) >= 8
        ),
        "code_signature": code_signature,
    }


def inspect_macho(data: bytes) -> dict[str, Any]:
    if len(data) < 8:
        raise ValueError("truncated Mach-O image")
    magic = data[:4]
    fat_endian: str | None = None
    fat64 = False
    if magic == b"\xca\xfe\xba\xbe":
        fat_endian = ">"
    elif magic == b"\xbe\xba\xfe\xca":
        fat_endian = "<"
    elif magic == b"\xca\xfe\xba\xbf":
        fat_endian, fat64 = ">", True
    elif magic == b"\xbf\xba\xfe\xca":
        fat_endian, fat64 = "<", True
    if fat_endian is not None:
        nfat = struct.unpack_from(f"{fat_endian}I", data, 4)[0]
        if nfat == 0 or nfat > 16:
            raise ValueError("not a Mach-O universal binary")
        entry_size = 32 if fat64 else 20
        position = 8
        slices: list[dict[str, Any]] = []
        architectures: list[str] = []
        for _ in range(nfat):
            if position + entry_size > len(data):
                raise ValueError("truncated Mach-O universal header")
            cputype = struct.unpack_from(f"{fat_endian}I", data, position)[0]
            if fat64:
                offset, size = struct.unpack_from(f"{fat_endian}QQ", data, position + 8)
            else:
                offset, size = struct.unpack_from(f"{fat_endian}II", data, position + 8)
            position += entry_size
            if offset + size > len(data):
                raise ValueError("Mach-O slice extends past end of file")
            try:
                thin = _macho_thin(data[offset : offset + size])
            except ValueError as exc:
                thin = {
                    "arch": _CPU_TYPES.get(cputype, "unknown"),
                    "signed": False,
                    "error": str(exc),
                }
            thin["arch"] = thin.get("arch") or _CPU_TYPES.get(cputype, "unknown")
            slices.append(thin)
            architectures.append(thin["arch"])
        return {
            "format": "macho",
            "arch": "universal" if len(slices) > 1 else architectures[0],
            "architectures": architectures,
            "signed": all(slice_info.get("signed") for slice_info in slices),
            "slices": slices,
        }
    thin = _macho_thin(data)
    thin["format"] = "macho"
    thin["architectures"] = [thin["arch"]]
    return thin


# ---------------------------------------------------------------------------
# Format detection and classification


def detect_format(head: bytes, tail: bytes, size: int) -> str:
    if head[:2] == b"MZ":
        return "pe"
    if head[:4] in (
        b"\xce\xfa\xed\xfe",
        b"\xcf\xfa\xed\xfe",
        b"\xfe\xed\xfa\xce",
        b"\xfe\xed\xfa\xcf",
        b"\xca\xfe\xba\xbe",
        b"\xbe\xba\xfe\xca",
        b"\xca\xfe\xba\xbf",
        b"\xbf\xba\xfe\xca",
    ):
        if head[:4] == b"\xca\xfe\xba\xbe":
            count = struct.unpack_from(">I", head, 4)[0] if len(head) >= 8 else 0
            if count == 0 or count > 16:
                return "other"
        return "macho"
    if head[:4] == b"\x7fELF":
        return "elf"
    if head[:4] in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
        return "zip"
    if head[:2] == b"\x1f\x8b":
        return "gzip"
    if head[:6] == b"\xfd7zXZ\x00":
        return "xz"
    if head[:4] == b"\x28\xb5\x2f\xfd":
        return "zstd"
    if head[:3] == b"BZh":
        return "bzip2"
    if head[:8] == b"!<arch>\n":
        return "ar"
    if head[:4] == b"xar!":
        return "xar"
    if size >= 512 and tail[-512:-508] == b"koly":
        return "dmg"
    if head[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "ole"
    if len(head) >= 262 and head[257:262] == b"ustar":
        return "tar"
    return "other"


def inspect_file(path: Path) -> dict[str, Any]:
    path = Path(path)
    if not path.is_file():
        raise ReleaseError(f"file not found: {path}")
    size = path.stat().st_size
    with open(path, "rb") as handle:
        head = handle.read(4096)
        tail = b""
        if size >= 512:
            handle.seek(-512, os.SEEK_END)
            tail = handle.read(512)
    fmt = detect_format(head, tail, size)
    if fmt == "pe":
        data = path.read_bytes()
        try:
            info = inspect_pe(data)
        except ValueError as exc:
            info = {"format": "pe", "arch": "unknown", "signed": False, "error": str(exc)}
    elif fmt == "macho":
        data = path.read_bytes()
        try:
            info = inspect_macho(data)
        except ValueError as exc:
            info = {"format": "macho", "arch": "unknown", "signed": False, "error": str(exc)}
    else:
        info = {"format": fmt}
    info["size"] = size
    return info


def classify_artifact(name: str) -> tuple[str, str | None, str | None]:
    """Return ``(kind, platform, arch)`` inferred from a release file name."""
    lower = name.lower()
    base = lower.rsplit("/", 1)[-1]
    platform: str | None = None
    if any(token in lower for token in ("windows", "-win", "_win", "win32", "win64")):
        platform = "windows"
    elif any(token in lower for token in ("macos", "darwin", "osx", "-mac", "_mac")):
        platform = "macos"
    elif "linux" in lower:
        platform = "linux"
    arch: str | None = None
    if "universal" in lower:
        arch = "universal"
    elif any(token in lower for token in ("arm64", "aarch64")):
        arch = "arm64"
    elif any(token in lower for token in ("x86_64", "x64", "amd64")):
        arch = "x64"
    elif any(token in lower for token in ("x86", "ia32", "i386", "i686", "win32")):
        arch = "x86"
    if base.endswith(".exe"):
        kind = "windows-executable"
    elif base.endswith(".msi"):
        kind = "windows-installer"
    elif base.endswith(".dll"):
        kind = "windows-library"
    elif base.endswith(".dmg"):
        kind = "macos-disk-image"
    elif base.endswith(".pkg"):
        kind = "macos-installer"
    elif base.endswith(".app"):
        kind = "macos-app-bundle"
    elif base.endswith(".appimage"):
        kind = "linux-appimage"
    elif base.endswith(".deb"):
        kind = "linux-deb"
    elif base.endswith(".rpm"):
        kind = "linux-rpm"
    elif base.endswith(".whl"):
        kind = "python-wheel"
    elif base.endswith((".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".tar")):
        kind = "source-archive"
    elif base.endswith(".zip"):
        kind = "zip-archive"
    elif base.endswith(".oxt"):
        kind = "libreoffice-extension"
    else:
        kind = "other"
    return kind, platform, arch


# ---------------------------------------------------------------------------
# Detached signatures


def signature_files_for(path: Path) -> list[dict[str, str]]:
    path = Path(path)
    found: list[dict[str, str]] = []
    for suffix, scheme in (
        (".asc", "openpgp"),
        (".sig", "openpgp"),
        (".minisig", "minisign"),
    ):
        candidate = path.with_name(path.name + suffix)
        if candidate.is_file():
            found.append({"file": candidate.name, "scheme": scheme})
    return found


def _find_tool(name: str, explicit: str | None = None) -> str | None:
    if explicit:
        resolved = shutil.which(explicit) or (explicit if Path(explicit).is_file() else None)
        return resolved
    env_key = "FORMULARLY_" + name.upper().replace("-", "_")
    env_value = os.environ.get(env_key)
    if env_value:
        return shutil.which(env_value) or (env_value if Path(env_value).is_file() else None)
    return shutil.which(name)


def _run_command(cmd: Sequence[str], timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(cmd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def verify_gpg_signature(
    target: Path,
    signature: Path,
    gpg: str,
    homedir: str | None = None,
) -> dict[str, Any]:
    cmd = [gpg, "--batch", "--no-tty", "--status-fd", "1"]
    if homedir:
        cmd.extend(["--homedir", homedir])
    cmd.extend(["--verify", str(signature), str(target)])
    try:
        proc = _run_command(cmd)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "status": "error", "detail": str(exc)}
    fingerprint = None
    signer = None
    status = "failed"
    for line in proc.stdout.splitlines():
        if not line.startswith("[GNUPG:] "):
            continue
        fields = line[len("[GNUPG:] ") :].split(" ")
        keyword = fields[0] if fields else ""
        if keyword == "GOODSIG" and len(fields) >= 3:
            signer = " ".join(fields[2:])
            status = "good"
        elif keyword == "VALIDSIG" and len(fields) >= 2:
            fingerprint = fields[1]
        elif keyword in ("BADSIG", "ERRSIG", "NO_PUBKEY", "EXPKEYSIG", "REVKEYSIG"):
            status = keyword.lower()
    ok = proc.returncode == 0 and status == "good" and fingerprint is not None
    return {
        "ok": ok,
        "status": "verified" if ok else status,
        "signer": signer,
        "fingerprint": fingerprint,
        "detail": proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else "",
    }


def verify_minisign_signature(
    target: Path,
    signature: Path,
    public_key: str,
    minisign: str,
) -> dict[str, Any]:
    cmd = [
        minisign,
        "-V",
        "-m",
        str(target),
        "-x",
        str(signature),
        "-p",
        str(public_key),
    ]
    try:
        proc = _run_command(cmd)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "status": "error", "detail": str(exc)}
    output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    trusted_comment = None
    for line in output.splitlines():
        if line.strip().startswith("Trusted comment:"):
            trusted_comment = line.split(":", 1)[1].strip()
    ok = proc.returncode == 0 and "verified" in output.lower()
    return {
        "ok": ok,
        "status": "verified" if ok else "failed",
        "trusted_comment": trusted_comment,
        "detail": "" if ok else output.strip(),
    }


def verify_osslsigncode(
    target: Path,
    osslsigncode: str,
    ca_file: str | None = None,
) -> dict[str, Any]:
    cmd = [osslsigncode, "verify", "-in", str(target)]
    if ca_file:
        cmd.extend(["-CAfile", str(ca_file)])
    try:
        proc = _run_command(cmd)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "detail": str(exc)}
    output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    ok = proc.returncode == 0 and "Signature verification: ok" in output
    return {
        "ok": ok,
        "detail": "Signature verification: ok" if ok else "osslsigncode verification failed",
    }


def verify_codesign(target: Path, codesign: str) -> dict[str, Any]:
    cmd = [codesign, "--verify", "--deep", "--strict", "--verbose=2", str(target)]
    try:
        proc = _run_command(cmd)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"ok": False, "detail": str(exc)}
    output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    ok = proc.returncode == 0
    return {
        "ok": ok,
        "detail": output.strip() if not ok else "codesign verification succeeded",
    }


# ---------------------------------------------------------------------------
# Manifest generation and verification


def build_manifest(
    dist: Path,
    version: str = DEFAULT_PRODUCT_VERSION,
    commit: str | None = None,
    source_url: str | None = None,
    notes: str | None = None,
    created: str | None = None,
    excludes: Sequence[str] = (),
) -> dict[str, Any]:
    dist = Path(dist)
    artifacts = iter_artifacts(dist, excludes)
    if not artifacts:
        raise ReleaseError(f"no release files found in {dist}")
    checksum_entries: list[dict[str, Any]] = []
    for algorithm in CHECKSUM_ALGORITHMS:
        name = CHECKSUM_FILENAMES[algorithm]
        path = dist / name
        if not path.is_file():
            continue
        checksum_entries.append(
            {
                "name": name,
                "algorithm": algorithm,
                "size": path.stat().st_size,
                "sha256": hash_file(path, "sha256"),
                "sha512": hash_file(path, "sha512"),
                "detached_signatures": signature_files_for(path),
            }
        )
    if not checksum_entries:
        raise ReleaseError(
            "no checksum files found; run the checksums command before creating the manifest"
        )
    files: list[dict[str, Any]] = []
    for rel, path in artifacts:
        _validate_relative_name(rel)
        entry: dict[str, Any] = {
            "name": rel,
            "size": path.stat().st_size,
            "sha256": hash_file(path, "sha256"),
            "sha512": hash_file(path, "sha512"),
        }
        kind, platform, arch = classify_artifact(rel)
        entry["kind"] = kind
        if platform:
            entry["platform"] = platform
        if arch:
            entry["arch"] = arch
        try:
            entry["inspection"] = inspect_file(path)
        except (ReleaseError, OSError) as exc:
            entry["inspection"] = {"format": "other", "error": str(exc)}
        detached = signature_files_for(path)
        if detached:
            entry["detached_signatures"] = detached
        files.append(entry)
    manifest: dict[str, Any] = {
        "schema": SCHEMA,
        "product": PRODUCT,
        "version": version,
        "created": created or _utc_now_iso(),
        "files": files,
        "checksum_files": checksum_entries,
    }
    source: dict[str, str] = {}
    if commit:
        source["commit"] = commit
    if source_url:
        source["url"] = source_url
    if notes:
        source["notes"] = notes
    if source:
        manifest["source"] = source
    return manifest


def write_manifest(dist: Path, manifest: dict[str, Any]) -> Path:
    target = Path(dist) / "RELEASE.json"
    payload = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    target.write_bytes(payload.encode("utf-8"))
    return target


def load_manifest(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReleaseError(f"cannot read manifest {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ReleaseError(f"manifest {path} is not a JSON object")
    return data


def verify_manifest(
    dist: Path,
    manifest: dict[str, Any],
    artifacts: Sequence[tuple[str, Path]],
    allow_extra: bool = False,
) -> dict[str, Any]:
    dist = Path(dist)
    errors: list[str] = []
    if manifest.get("schema") != SCHEMA:
        errors.append(f"unexpected manifest schema: {manifest.get('schema')!r}")
    if manifest.get("product") != PRODUCT:
        errors.append(f"unexpected product name: {manifest.get('product')!r}")
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        errors.append("manifest has no file entries")
        entries = []
    listed: set[str] = set()
    checked = 0
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            errors.append("manifest contains an invalid file entry")
            continue
        name = entry["name"]
        try:
            _validate_relative_name(name)
        except ReleaseError as exc:
            errors.append(str(exc))
            continue
        if name in listed:
            errors.append(f"duplicate manifest entry: {name}")
            continue
        listed.add(name)
        path = dist / PurePosixPath(name)
        if not path.is_file() or path.is_symlink():
            errors.append(f"missing file: {name}")
            continue
        checked += 1
        if path.stat().st_size != entry.get("size"):
            errors.append(f"size mismatch: {name}")
        for algorithm in ("sha256", "sha512"):
            expected = entry.get(algorithm)
            if not expected:
                errors.append(f"manifest entry missing {algorithm}: {name}")
            elif hash_file(path, algorithm) != expected:
                errors.append(f"{algorithm} mismatch: {name}")
        recorded = (entry.get("inspection") or {}).get("signed")
        if recorded is not None:
            try:
                current = inspect_file(path)
            except (ReleaseError, OSError) as exc:
                errors.append(f"cannot inspect {name}: {exc}")
                continue
            if current.get("signed") != recorded:
                errors.append(
                    f"signature state changed for {name}: "
                    f"manifest={recorded!r}, current={current.get('signed')!r}"
                )
    artifact_names = {rel for rel, _ in artifacts}
    extras = sorted(name for name in artifact_names if name not in listed)
    if extras and not allow_extra:
        errors.append("files not listed in manifest: " + ", ".join(extras))
    for entry in manifest.get("checksum_files", []) or []:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            errors.append("manifest contains an invalid checksum entry")
            continue
        name = entry["name"]
        path = dist / name
        if not path.is_file():
            errors.append(f"missing checksum file: {name}")
            continue
        if path.stat().st_size != entry.get("size"):
            errors.append(f"size mismatch: {name}")
        for algorithm in ("sha256", "sha512"):
            expected = entry.get(algorithm)
            if expected and hash_file(path, algorithm) != expected:
                errors.append(f"{algorithm} mismatch: {name}")
    return {"ok": not errors, "errors": errors, "files_checked": checked}


# ---------------------------------------------------------------------------
# Release verification orchestration


def verify_release(
    dist: Path,
    *,
    excludes: Sequence[str] = (),
    allow_extra: bool = False,
    require_signed: bool = False,
    require_manifest: bool = False,
    checksums_only: bool = False,
    gpg_path: str | None = None,
    gpg_homedir: str | None = None,
    minisign_path: str | None = None,
    minisign_pubkey: str | None = None,
    osslsigncode_path: str | None = None,
    ca_file: str | None = None,
) -> dict[str, Any]:
    dist = Path(dist)
    if not dist.is_dir():
        raise ReleaseError(f"release directory not found: {dist}")
    artifacts = iter_artifacts(dist, excludes)
    checks: list[dict[str, str]] = []

    def add_check(name: str, status: str, detail: str = "") -> None:
        checks.append({"name": name, "status": status, "detail": detail})

    gpg = _find_tool("gpg", gpg_path)
    minisign = _find_tool("minisign", minisign_path)
    osslsigncode = _find_tool("osslsigncode", osslsigncode_path)
    codesign = _find_tool("codesign")
    if osslsigncode_path and osslsigncode is None:
        add_check("authenticode", "failed", f"osslsigncode not found: {osslsigncode_path}")

    checksum_results: dict[str, dict[str, Any]] = {}
    listing_by_checksum: dict[str, set[str]] = {}
    signed_checksums: set[str] = set()
    sums_files: list[Path] = []

    for algorithm in CHECKSUM_ALGORITHMS:
        sums = dist / CHECKSUM_FILENAMES[algorithm]
        if not sums.is_file():
            if algorithm == "sha256":
                add_check(f"checksums:{sums.name}", "failed", "file not found")
            continue
        sums_files.append(sums)
        result = verify_checksum_file(
            dist, sums, algorithm, artifacts, allow_extra=allow_extra
        )
        checksum_results[sums.name] = result
        listing_by_checksum[sums.name] = set(result.get("listed", []))
        add_check(
            f"checksums:{sums.name}",
            "ok" if result["ok"] else "failed",
            _summarise_checksum_result(result),
        )
    if not sums_files:
        add_check("checksums", "failed", "no SHA256SUMS or SHA512SUMS file found")

    # Detached signatures on checksum files, the manifest and artifacts.
    detached_results: dict[str, list[dict[str, Any]]] = {}
    if not checksums_only:
        signature_targets = list(sums_files)
        manifest_path_candidate = dist / "RELEASE.json"
        if manifest_path_candidate.is_file():
            signature_targets.append(manifest_path_candidate)
        signature_targets.extend(path for _, path in artifacts)
        for target in signature_targets:
            signatures = signature_files_for(target)
            if not signatures:
                continue
            records: list[dict[str, Any]] = []
            for entry in signatures:
                signature_path = target.with_name(entry["file"])
                record: dict[str, Any] = {"file": entry["file"], "scheme": entry["scheme"]}
                if entry["scheme"] == "openpgp":
                    if gpg is None:
                        record.update({"ok": False, "status": "gpg-not-found"})
                    else:
                        record.update(
                            verify_gpg_signature(target, signature_path, gpg, gpg_homedir)
                        )
                else:
                    if minisign is None:
                        record.update({"ok": False, "status": "minisign-not-found"})
                    elif not minisign_pubkey:
                        record.update({"ok": False, "status": "public-key-missing"})
                    else:
                        record.update(
                            verify_minisign_signature(
                                target, signature_path, minisign_pubkey, minisign
                            )
                        )
                records.append(record)
                if target in sums_files and record.get("ok"):
                    signed_checksums.add(target.name)
            detached_results[str(target.resolve())] = records
            for record in records:
                state = "ok" if record.get("ok") else "failed"
                detail = record.get("status", "")
                if record.get("signer"):
                    detail += f" signer={record['signer']}"
                if record.get("fingerprint"):
                    detail += f" fingerprint={record['fingerprint']}"
                add_check(f"signature:{target.name}:{record['file']}", state, detail.strip())

    file_records: list[dict[str, Any]] = []
    for rel, path in artifacts:
        try:
            inspection = inspect_file(path)
        except (ReleaseError, OSError) as exc:
            inspection = {"format": "other", "error": str(exc)}
        record: dict[str, Any] = {
            "name": rel,
            "format": inspection.get("format"),
            "signed": inspection.get("signed"),
            "inspection": inspection,
        }
        if not checksums_only:
            detached = detached_results.get(str(path.resolve()))
            if detached is None:
                detached = []
                for entry in signature_files_for(path):
                    sig_path = path.with_name(entry["file"])
                    item: dict[str, Any] = {"file": entry["file"], "scheme": entry["scheme"]}
                    if entry["scheme"] == "openpgp" and gpg is not None:
                        item.update(verify_gpg_signature(path, sig_path, gpg, gpg_homedir))
                    elif entry["scheme"] == "minisign" and minisign and minisign_pubkey:
                        item.update(
                            verify_minisign_signature(path, sig_path, minisign_pubkey, minisign)
                        )
                    else:
                        item.update({"ok": False, "status": "unavailable"})
                    detached.append(item)
            record["detached_signatures"] = detached
            embedded_ok = inspection.get("signed") is True
            detached_ok = any(item.get("ok") for item in detached)
            covered_by: str | None = None
            if embedded_ok:
                covered_by = "embedded"
            elif detached_ok:
                covered_by = "detached"
            else:
                for sums_name, names in listing_by_checksum.items():
                    if sums_name in signed_checksums and rel in names:
                        if checksum_results.get(sums_name, {}).get("ok"):
                            covered_by = "signed-checksums"
                            break
            record["covered_by"] = covered_by
            if inspection.get("format") == "pe":
                if inspection.get("signed") is True and osslsigncode is not None:
                    external = verify_osslsigncode(path, osslsigncode, ca_file)
                    record["authenticode_verify"] = external
                    if not external.get("ok"):
                        add_check(
                            f"authenticode:{rel}",
                            "failed",
                            external.get("detail", "verification failed"),
                        )
                    else:
                        add_check(f"authenticode:{rel}", "ok", "Authenticode signature verified")
            elif inspection.get("format") == "macho" and codesign is not None:
                external = verify_codesign(path, codesign)
                record["codesign_verify"] = external
                if not external.get("ok"):
                    add_check(
                        f"codesign:{rel}",
                        "failed",
                        external.get("detail", "verification failed"),
                    )
                else:
                    add_check(f"codesign:{rel}", "ok", "code signature verified")
        file_records.append(record)

    if not checksums_only and osslsigncode is None and any(
        record.get("format") == "pe" for record in file_records
    ):
        add_check(
            "authenticode",
            "warning",
            "osslsigncode not found; Authenticode trust chains were not verified",
        )

    if not checksums_only and require_signed:
        uncovered = [record["name"] for record in file_records if not record.get("covered_by")]
        if uncovered:
            add_check(
                "signatures:coverage",
                "failed",
                "unsigned release files: " + ", ".join(uncovered),
            )
        else:
            add_check("signatures:coverage", "ok", "all release files are signed or covered")
    elif not checksums_only:
        unsigned = [record["name"] for record in file_records if not record.get("covered_by")]
        if unsigned:
            add_check(
                "signatures:coverage",
                "warning",
                "unsigned release files: " + ", ".join(unsigned),
            )

    manifest_result: dict[str, Any] | None = None
    manifest_path = dist / "RELEASE.json"
    if manifest_path.is_file():
        try:
            manifest = load_manifest(manifest_path)
            manifest_result = verify_manifest(dist, manifest, artifacts, allow_extra=allow_extra)
            add_check(
                "manifest:RELEASE.json",
                "ok" if manifest_result["ok"] else "failed",
                (
                    f"{manifest_result['files_checked']} file(s) match the manifest"
                    if manifest_result["ok"]
                    else "; ".join(manifest_result["errors"][:5])
                ),
            )
        except ReleaseError as exc:
            manifest_result = {"ok": False, "errors": [str(exc)]}
            add_check("manifest:RELEASE.json", "failed", str(exc))
    elif require_manifest:
        add_check("manifest:RELEASE.json", "failed", "file not found")
    else:
        add_check("manifest:RELEASE.json", "warning", "file not found")

    failed = [check for check in checks if check["status"] == "failed"]
    return {
        "dist": str(dist.resolve()),
        "product": PRODUCT,
        "ok": not failed,
        "checks": checks,
        "files": file_records,
        "manifest": manifest_result,
        "tools": {
            "gpg": gpg,
            "minisign": minisign,
            "osslsigncode": osslsigncode,
            "codesign": codesign,
        },
    }


def print_verify_report(report: dict[str, Any]) -> None:
    print(f"Release verification: {report['dist']}")
    for check in report["checks"]:
        label = check["status"].upper()
        detail = f" - {check['detail']}" if check.get("detail") else ""
        print(f"  [{label:<7}] {check['name']}{detail}")
    failed = sum(1 for check in report["checks"] if check["status"] == "failed")
    warnings = sum(1 for check in report["checks"] if check["status"] == "warning")
    if failed:
        print(f"Result: FAILED ({failed} failed, {warnings} warning(s))")
    elif warnings:
        print(f"Result: OK ({warnings} warning(s))")
    else:
        print("Result: OK")


def print_inspect(info: dict[str, Any], name: str) -> None:
    fmt = info.get("format", "unknown")
    if fmt == "pe":
        signed = info.get("signed")
        state = "signed" if signed else "unsigned"
        arch = info.get("arch", "unknown")
        print(f"{name}: PE ({arch}) - {state}")
        auth = info.get("authenticode") or {}
        if auth.get("present"):
            for index, signature in enumerate(auth.get("signatures", [])):
                digest_state = signature.get("digest_ok")
                digest_text = (
                    "digest matches"
                    if digest_state is True
                    else "digest mismatch"
                    if digest_state is False
                    else "digest unknown"
                )
                print(
                    f"  signature {index + 1}: revision {signature.get('revision', '?')}, "
                    f"{signature.get('digest_algorithm') or 'unknown digest'}, {digest_text}"
                )
                for certificate in signature.get("certificates", []):
                    print(f"    subject: {certificate.get('subject')}")
                    print(f"    issuer:  {certificate.get('issuer')}")
                    print(f"    serial:  {certificate.get('serial')}")
                    print(
                        f"    valid:   {certificate.get('not_before')} .. "
                        f"{certificate.get('not_after')}"
                    )
                if signature.get("error"):
                    print(f"    error:   {signature['error']}")
            for error in auth.get("errors", []):
                print(f"  error: {error}")
        else:
            print("  no Authenticode signature")
    elif fmt == "macho":
        state = "signed" if info.get("signed") else "unsigned"
        print(f"{name}: Mach-O ({info.get('arch', 'unknown')}) - {state}")
        for index, slice_info in enumerate(info.get("slices", [info])):
            signature = slice_info.get("code_signature")
            if signature:
                print(
                    f"  slice {index + 1} ({slice_info.get('arch')}): "
                    f"code signature {signature.get('size', 0)} bytes, "
                    f"magic {'ok' if signature.get('magic_ok') else 'bad'}"
                )
            else:
                print(f"  slice {index + 1} ({slice_info.get('arch')}): no code signature")
    else:
        print(f"{name}: {fmt} format (no embedded signature)")
    if info.get("error"):
        print(f"  error: {info['error']}")


# ---------------------------------------------------------------------------
# Command-line interface


def _cmd_checksums(args: argparse.Namespace) -> int:
    algorithms: Sequence[str]
    if args.algorithm == "all":
        algorithms = CHECKSUM_ALGORITHMS
    else:
        algorithms = (args.algorithm,)
    written = write_checksums(Path(args.dist), algorithms, args.exclude or ())
    artifacts = iter_artifacts(Path(args.dist), args.exclude or ())
    for algorithm, path in written.items():
        print(f"{path.name}: {len(artifacts)} file(s), {algorithm}")
    return 0


def _cmd_manifest(args: argparse.Namespace) -> int:
    dist = Path(args.dist)
    version = args.product_version or os.environ.get(
        "FORMULARLY_VERSION", DEFAULT_PRODUCT_VERSION
    )
    manifest = build_manifest(
        dist,
        version=version,
        commit=args.commit,
        source_url=args.source_url,
        notes=args.notes,
        created=args.created,
        excludes=args.exclude or (),
    )
    target = write_manifest(dist, manifest)
    print(
        f"{target.name}: {len(manifest['files'])} file(s), "
        f"version {manifest['version']}"
    )
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    report = verify_release(
        Path(args.dist),
        excludes=args.exclude or (),
        allow_extra=args.allow_extra,
        require_signed=args.require_signed,
        require_manifest=args.require_manifest,
        checksums_only=args.checksums_only,
        gpg_path=args.gpg,
        gpg_homedir=args.gpg_homedir,
        minisign_path=args.minisign,
        minisign_pubkey=args.minisign_pubkey,
        osslsigncode_path=args.osslsigncode,
        ca_file=args.ca_file,
    )
    if args.json:
        Path(args.json).write_bytes(
            (json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        )
    if args.quiet:
        if not report["ok"]:
            for check in report["checks"]:
                if check["status"] == "failed":
                    print(f"FAILED {check['name']}: {check.get('detail', '')}")
    else:
        print_verify_report(report)
    return 0 if report["ok"] else 1


def _cmd_inspect(args: argparse.Namespace) -> int:
    path = Path(args.file)
    display_name = path.name
    if path.is_dir() and path.name.endswith(".app"):
        macos_dir = path / "Contents" / "MacOS"
        executable = macos_dir / path.name[: -len(".app")]
        if not executable.is_file():
            candidates = sorted(
                candidate
                for candidate in (macos_dir.glob("*") if macos_dir.is_dir() else [])
                if candidate.is_file()
            )
            if not candidates:
                raise ReleaseError(f"no executable found inside app bundle: {path}")
            executable = candidates[0]
        display_name = f"{path.name}/Contents/MacOS/{executable.name}"
        path = executable
    info = inspect_file(path)
    if args.json:
        print(json.dumps(info, indent=2, ensure_ascii=False))
    else:
        print_inspect(info, display_name)
    if args.require_signed and info.get("signed") is not True:
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="formularly_release.py",
        description="Checksums, provenance manifests and signature verification for Formularly releases.",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {TOOL_VERSION}"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    checksums = sub.add_parser("checksums", help="write SHA256SUMS and SHA512SUMS")
    checksums.add_argument("dist", help="release directory")
    checksums.add_argument(
        "--algorithm",
        choices=("sha256", "sha512", "all"),
        default="all",
        help="checksum algorithm to write (default: both)",
    )
    checksums.add_argument(
        "--exclude", action="append", default=[], help="glob pattern to skip (repeatable)"
    )
    checksums.set_defaults(func=_cmd_checksums)

    manifest = sub.add_parser("manifest", help="write RELEASE.json")
    manifest.add_argument("dist", help="release directory")
    manifest.add_argument(
        "--product-version",
        default=None,
        help=f"product version recorded in the manifest (default: {DEFAULT_PRODUCT_VERSION})",
    )
    manifest.add_argument("--commit", default=None, help="source revision identifier")
    manifest.add_argument("--source-url", default=None, help="source archive URL")
    manifest.add_argument("--notes", default=None, help="free-form release note")
    manifest.add_argument(
        "--created",
        default=None,
        help="creation timestamp in ISO 8601 UTC form (default: now or SOURCE_DATE_EPOCH)",
    )
    manifest.add_argument(
        "--exclude", action="append", default=[], help="glob pattern to skip (repeatable)"
    )
    manifest.set_defaults(func=_cmd_manifest)

    verify = sub.add_parser(
        "verify", help="verify checksums, signatures and the provenance manifest"
    )
    verify.add_argument("dist", help="release directory")
    verify.add_argument("--exclude", action="append", default=[])
    verify.add_argument(
        "--allow-extra",
        action="store_true",
        help="tolerate files that are not listed in the checksum file or manifest",
    )
    verify.add_argument(
        "--require-signed",
        action="store_true",
        help="fail unless every release file has a valid signature or signed checksum coverage",
    )
    verify.add_argument(
        "--require-manifest",
        action="store_true",
        help="fail when RELEASE.json is missing",
    )
    verify.add_argument(
        "--checksums-only",
        action="store_true",
        help="verify checksum files only, skipping signature inspection",
    )
    verify.add_argument("--gpg", default=None, help="path to the gpg executable")
    verify.add_argument("--gpg-homedir", default=None, help="GnuPG home directory")
    verify.add_argument("--minisign", default=None, help="path to the minisign executable")
    verify.add_argument(
        "--minisign-pubkey",
        default=os.environ.get("FORMULARLY_MINISIGN_PUBKEY"),
        help="minisign public key file used to verify .minisig files",
    )
    verify.add_argument(
        "--osslsigncode", default=None, help="path to the osslsigncode executable"
    )
    verify.add_argument(
        "--ca-file",
        default=None,
        help="CA bundle passed to osslsigncode for test or private certificates",
    )
    verify.add_argument("--json", default=None, help="write a JSON report to this path")
    verify.add_argument("--quiet", action="store_true", help="print failures only")
    verify.set_defaults(func=_cmd_verify)

    inspect = sub.add_parser(
        "inspect", help="inspect the embedded signature of an executable or package"
    )
    inspect.add_argument("file", help="file to inspect")
    inspect.add_argument("--json", action="store_true", help="print JSON")
    inspect.add_argument(
        "--require-signed",
        action="store_true",
        help="return a non-zero exit code when the file is unsigned",
    )
    inspect.set_defaults(func=_cmd_inspect)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ReleaseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
