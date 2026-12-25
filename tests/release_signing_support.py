"""Shared helpers for the release-signing test suite."""
from __future__ import annotations

import hashlib
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
TOOL = SCRIPTS / "formularly_release.py"

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import formularly_release as fr  # noqa: E402


def run_command(args, *, env=None, cwd=None, timeout=180, text=True):
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        [str(a) for a in args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=text,
        encoding="utf-8" if text else None,
        errors="replace" if text else None,
        env=merged_env,
        cwd=str(cwd) if cwd else None,
        timeout=timeout,
        check=False,
    )


def run_tool(*args, env=None, cwd=None):
    return run_command([sys.executable, TOOL, *args], env=env, cwd=cwd)


def run_script(script, *args, env=None, cwd=None):
    return run_command(["bash", str(SCRIPTS / script), *args], env=env, cwd=cwd)


def write_bytes(path: Path, data: bytes) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def write_text(path: Path, text: str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_pe(path: Path, *, pe32: bool = False, machine: int | None = None, code: bytes = b"\xC3") -> Path:
    """Create a minimal but structurally valid PE32 or PE32+ image."""
    if machine is None:
        machine = 0x014C if pe32 else 0x8664
    dos = bytearray(0x80)
    dos[0:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 0x80)
    optional_size = 224 if pe32 else 240
    coff = struct.pack("<HHIIIHH", machine, 1, 0, 0, 0, optional_size, 0x0102 if pe32 else 0x0022)
    opt = bytearray(optional_size)
    struct.pack_into("<H", opt, 0, 0x10B if pe32 else 0x20B)
    opt[2] = 14
    struct.pack_into("<I", opt, 4, 0x200)  # SizeOfCode
    struct.pack_into("<I", opt, 16, 0x1000)  # AddressOfEntryPoint
    struct.pack_into("<I", opt, 20, 0x1000)  # BaseOfCode
    if pe32:
        struct.pack_into("<I", opt, 24, 0x2000)  # BaseOfData
        struct.pack_into("<I", opt, 28, 0x400000)  # ImageBase
    else:
        struct.pack_into("<Q", opt, 24, 0x140000000)  # ImageBase
    struct.pack_into("<I", opt, 32, 0x1000)  # SectionAlignment
    struct.pack_into("<I", opt, 36, 0x200)  # FileAlignment
    struct.pack_into("<HHHHHH", opt, 40, 6, 0, 0, 0, 6, 0)
    struct.pack_into("<I", opt, 56, 0x2000)  # SizeOfImage
    struct.pack_into("<I", opt, 60, 0x200)  # SizeOfHeaders
    struct.pack_into("<H", opt, 68, 3)  # Subsystem: console
    struct.pack_into("<H", opt, 70, 0x8160)  # DllCharacteristics
    if pe32:
        struct.pack_into("<IIII", opt, 72, 0x100000, 0x1000, 0x100000, 0x1000)
        struct.pack_into("<I", opt, 88, 0)  # LoaderFlags
        struct.pack_into("<I", opt, 92, 16)  # NumberOfRvaAndSizes
    else:
        struct.pack_into("<QQQQ", opt, 72, 0x100000, 0x1000, 0x100000, 0x1000)
        struct.pack_into("<I", opt, 104, 0)  # LoaderFlags
        struct.pack_into("<I", opt, 108, 16)  # NumberOfRvaAndSizes
    section = bytearray(40)
    section[0:8] = b".text\0\0\0"
    struct.pack_into("<IIII", section, 8, 0x100, 0x1000, 0x200, 0x200)
    struct.pack_into("<I", section, 36, 0x60000020)
    header = bytes(dos) + b"PE\0\0" + coff + bytes(opt) + bytes(section)
    data = bytearray(0x400)
    data[: len(header)] = header
    data[0x200 : 0x200 + len(code)] = code
    return write_bytes(path, bytes(data))


def _macho_thin_bytes(cputype: int, signed: bool) -> bytes:
    header_size = 32
    if signed:
        ncmds = 1
        sizeofcmds = 16
        data_offset = header_size + sizeofcmds
        data_offset = (data_offset + 7) & ~7
        data_size = 16
    else:
        ncmds = 0
        sizeofcmds = 0
        data_offset = 0
        data_size = 0
    header = struct.pack(
        "<IIIIIIII",
        0xFEEDFACF,
        cputype,
        0,
        2,
        ncmds,
        sizeofcmds,
        0,
        0,
    )
    body = bytearray(header)
    if signed:
        body += struct.pack("<IIII", 0x1D, 16, data_offset, data_size)
        if len(body) < data_offset:
            body += b"\0" * (data_offset - len(body))
        body += struct.pack(">II", 0xFADE0CC0, data_size)
        body += b"\0" * (data_size - 8)
    return bytes(body)


def make_macho(path: Path, *, cputype: int = 0x0100000C, signed: bool = True) -> Path:
    return write_bytes(path, _macho_thin_bytes(cputype, signed))


def make_universal_macho(path: Path, slices: list[tuple[int, bool]]) -> Path:
    """Build a universal binary from ``(cputype, signed)`` entries."""
    nfat = len(slices)
    header_size = 8 + 20 * nfat
    offset = (header_size + 0xFF) & ~0xFF
    entries = []
    payload = bytearray(b"\0" * offset)
    for cputype, signed in slices:
        data = _macho_thin_bytes(cputype, signed)
        entries.append((cputype, 0, offset, len(data), 12))
        payload += data
        offset += len(data)
        offset = (offset + 0xFF) & ~0xFF
        payload += b"\0" * (offset - len(payload))
    header = bytearray(struct.pack(">II", 0xCAFEBABE, nfat))
    for cputype, subtype, off, size, align in entries:
        header += struct.pack(">IIIII", cputype, subtype, off, size, align)
    payload[: len(header)] = header
    return write_bytes(path, bytes(payload))


def make_fake_dmg(path: Path, payload: bytes = b"dmg") -> Path:
    data = bytearray(512)
    data[0 : len(payload)] = payload
    data[-512:-508] = b"koly"
    return write_bytes(path, bytes(data))


def tool_path(name: str) -> str | None:
    return shutil.which(name)


def write_executable(path: Path, content: str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    path.chmod(0o755)
    return path


def make_test_pki(workdir: Path, password: str = "formularly-test") -> dict[str, str] | None:
    """Generate a test PKI with make_test_cert.sh; return None when unavailable."""
    if os.name == "nt":
        return None
    if shutil.which("bash") is None or shutil.which("openssl") is None:
        return None
    outdir = Path(workdir) / "pki"
    proc = run_command(
        ["bash", SCRIPTS / "make_test_cert.sh", outdir, "--name", "Formularly Test", "--password", password],
        timeout=120,
    )
    if proc.returncode != 0:
        return None
    return {
        "dir": str(outdir),
        "root_pem": str(outdir / "formularly-test-root.pem"),
        "root_key": str(outdir / "formularly-test-root.key"),
        "leaf_pem": str(outdir / "formularly-test-codesign.pem"),
        "leaf_key": str(outdir / "formularly-test-codesign.key"),
        "pfx": str(outdir / "formularly-test-codesign.pfx"),
        "cer": str(outdir / "formularly-test-codesign.cer"),
        "password": password,
    }


def sign_pe_with_osslsigncode(
    osslsigncode: str, pki: dict[str, str], unsigned: Path, signed: Path
) -> subprocess.CompletedProcess:
    return run_command(
        [
            osslsigncode,
            "sign",
            "-pkcs12",
            pki["pfx"],
            "-pass",
            pki["password"],
            "-n",
            "Formularly",
            "-h",
            "sha256",
            "-in",
            unsigned,
            "-out",
            signed,
        ]
    )
