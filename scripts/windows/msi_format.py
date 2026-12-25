"""Pure-standard-library Windows Installer (MSI) and Cabinet (CAB) support.

The module writes and reads the compound-file database format used by Windows
Installer.  It is intentionally self-contained so an installer package can be
built and inspected on Linux or Windows without the Windows Installer SDK,
WiX, msitools or Python's platform-specific ``msilib`` module.

The writer emits:

* a version-3 OLE compound file with mini streams and DIFAT support;
* an MSI string pool, table streams and the ``_Tables``/``_Columns`` metadata;
* a Summary Information property set;
* an embedded cabinet (CAB) holding the files named by the File table;
* auxiliary OLE streams for Binary, Icon and cabinet payloads.

The reader validates the same structures and exposes the tables as plain
dictionaries for tests and packaging checks.
"""

from __future__ import annotations

import re
import struct
import uuid
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

CFB_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
CFB_ENDOFCHAIN = 0xFFFFFFFE
CFB_FREESECT = 0xFFFFFFFF
CFB_FATSECT = 0xFFFFFFFD
CFB_DIFSECT = 0xFFFFFFFC
CFB_MINI_CUTOFF = 4096
CFB_SECTOR_SIZE = 512
CFB_MINI_SECTOR_SIZE = 64

MSI_PACKAGE_CLSID = "000C1084-0000-0000-C000-000000000046"
TABLE_PREFIX = "\u4840"
SUMMARY_STREAM_NAME = "\u0005SummaryInformation"
SUMMARY_FMTID = bytes.fromhex("e0859ff2f94f6810ab9108002b27b3d9")
CODEPAGE_UTF8 = 65001
FIXED_FILETIME = 134116992000000000  # 2026-01-01 00:00:00 UTC
FIXED_DOS_DATE = ((2026 - 1980) << 9) | (1 << 5) | 1
FIXED_DOS_TIME = 0

# CustomAction table values used by the package's local data cleanup.
REMOVE_DATA_ACTION = "FormularlyRemoveData"
REMOVE_DATA_SET_DATA_ACTION = "FormularlySetRemoveData"
REMOVE_DATA_BINARY = "FormularlyRemoveData.dll"
REMOVE_DATA_ENTRY_POINT = "FormularlyRemoveData"
# [LocalAppDataFolder] is the installing user's %LOCALAPPDATA% and folder
# properties resolve with their trailing separator, so [LocalAppDataFolder]
# Formularly is %LOCALAPPDATA%\Formularly.
REMOVE_DATA_CUSTOM_ACTION_DATA = "base=[LocalAppDataFolder]Formularly;ui=[UILevel]"
REMOVE_DATA_CONDITION = 'REMOVE="ALL" AND NOT UPGRADINGPRODUCTCODE'
CUSTOM_ACTION_TYPE_DLL = 1
CUSTOM_ACTION_TYPE_EXE = 2
CUSTOM_ACTION_TYPE_JSCRIPT = 5
CUSTOM_ACTION_TYPE_PROPERTY = 51
CUSTOM_ACTION_IN_SCRIPT = 0x400
CUSTOM_ACTION_ROLLBACK = 0x100
CUSTOM_ACTION_COMMIT = 0x200
CUSTOM_ACTION_NO_IMPERSONATE = 0x800
CUSTOM_ACTION_BASIC_MASK = 0x3F
CUSTOM_ACTION_RUN_MASK = CUSTOM_ACTION_IN_SCRIPT | CUSTOM_ACTION_ROLLBACK | CUSTOM_ACTION_COMMIT
# msidbCustomActionTypeContinue: the installation goes on whatever the
# action returns.
CUSTOM_ACTION_CONTINUE = 0x40

# The immediate action in the same DLL that closes a running Formularly
# before InstallValidate checks for files in use. Without it the old
# programs keep running from renamed files after an upgrade or uninstall.
CLOSE_RUNNING_ACTION = "FormularlyCloseRunning"
CLOSE_RUNNING_ENTRY_POINT = "FormularlyCloseRunning"
CLOSE_RUNNING_TYPE = CUSTOM_ACTION_TYPE_DLL | CUSTOM_ACTION_CONTINUE


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def guid_bytes(text: str) -> bytes:
    """Return the 16-byte little-endian representation of a brace-wrapped GUID."""
    value = uuid.UUID(text.strip("{}"))
    return value.bytes_le


def guid_text(value: uuid.UUID) -> str:
    return "{" + str(value).upper() + "}"


def deterministic_guid(name: str) -> str:
    return guid_text(uuid.uuid5(uuid.NAMESPACE_URL, "https://formularly.invalid/" + name))


def _b64_value(ch: str) -> Optional[int]:
    if "0" <= ch <= "9":
        return ord(ch) - ord("0")
    if "A" <= ch <= "Z":
        return 10 + ord(ch) - ord("A")
    if "a" <= ch <= "z":
        return 36 + ord(ch) - ord("a")
    if ch == ".":
        return 62
    if ch == "_":
        return 63
    return None


def encode_stream_name(name: str, table: bool = False) -> str:
    """Encode an MSI table or payload stream name for the compound file."""
    out: List[str] = [TABLE_PREFIX] if table else []
    index = 0
    while index < len(name):
        first = _b64_value(name[index])
        if first is not None:
            if index + 1 < len(name):
                second = _b64_value(name[index + 1])
            else:
                second = None
            if second is not None:
                out.append(chr(0x3800 + (second << 6) + first))
                index += 2
                continue
            out.append(chr(0x4800 + first))
        else:
            out.append(name[index])
        index += 1
    return "".join(out)


def decode_stream_name(name: str) -> Tuple[str, bool]:
    is_table = name.startswith(TABLE_PREFIX)
    if is_table:
        name = name[len(TABLE_PREFIX):]
    out: List[str] = []
    for ch in name:
        value = ord(ch)
        if 0x3800 <= value < 0x4800:
            value -= 0x3800
            out.append(_b64_char(value & 0x3F))
            out.append(_b64_char(value >> 6))
        elif 0x4800 <= value < 0x4840:
            out.append(_b64_char(value - 0x4800))
        else:
            out.append(ch)
    return "".join(out), is_table


def _b64_char(value: int) -> str:
    if value < 10:
        return chr(ord("0") + value)
    if value < 36:
        return chr(ord("A") + value - 10)
    if value < 62:
        return chr(ord("a") + value - 36)
    if value == 62:
        return "."
    return "_"


# ---------------------------------------------------------------------------
# Cabinet (CAB) writer and reader
# ---------------------------------------------------------------------------

def _cab_checksum(data: bytes, seed: int = 0) -> int:
    checksum = seed
    whole = len(data) // 4
    for index in range(whole):
        checksum ^= struct.unpack_from("<I", data, index * 4)[0]
    tail = data[whole * 4:]
    if len(tail) == 3:
        checksum ^= (tail[0] << 16) | (tail[1] << 8) | tail[2]
    elif len(tail) == 2:
        checksum ^= (tail[0] << 8) | tail[1]
    elif len(tail) == 1:
        checksum ^= tail[0]
    return checksum & 0xFFFFFFFF


def _dos_datetime(date: int = FIXED_DOS_DATE, time: int = FIXED_DOS_TIME) -> Tuple[int, int]:
    return date, time


def build_cab(entries: Sequence[Tuple[str, bytes]], compress: bool = True) -> bytes:
    """Build a cabinet containing ``(name, data)`` entries in the given order."""
    if not entries:
        raise ValueError("a cabinet needs at least one file")
    if len(entries) > 0xFFFF:
        raise ValueError("too many files for one cabinet")
    stream = b"".join(data for _, data in entries)
    chunks: List[bytes] = []
    for offset in range(0, len(stream), 0x8000):
        chunk = stream[offset:offset + 0x8000]
        if compress:
            compressor = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
            chunks.append(b"CK" + compressor.compress(chunk) + compressor.flush())
        else:
            chunks.append(chunk)
    raw_chunks = [stream[offset:offset + 0x8000] for offset in range(0, len(stream), 0x8000)]
    if len(chunks) > 0xFFFF:
        raise ValueError("too many cabinet data blocks")
    header_size = 36
    folder_size = 8
    file_table_size = 0
    encoded_names: List[bytes] = []
    for name, _ in entries:
        encoded = name.encode("ascii")
        if b"\x00" in encoded or len(encoded) > 255:
            raise ValueError(f"invalid cabinet file name: {name!r}")
        encoded_names.append(encoded)
        file_table_size += 16 + len(encoded) + 1
    coff_files = header_size + folder_size
    data_start = coff_files + file_table_size
    data_size = sum(8 + len(chunk) for chunk in chunks)
    total_size = data_start + data_size
    out = bytearray()
    out += struct.pack(
        "<4sxxxxIxxxxIxxxxBBHHHHH",
        b"MSCF",
        total_size,
        coff_files,
        3,
        1,
        1,
        len(entries),
        0,
        0x0622,
        0,
    )
    out += struct.pack("<IHH", data_start, len(chunks), 1 if compress else 0)
    folder_offset = 0
    for (name, data), encoded in zip(entries, encoded_names):
        out += struct.pack(
            "<IIHHHH",
            len(data),
            folder_offset,
            0,
            FIXED_DOS_DATE,
            FIXED_DOS_TIME,
            0x20,
        )
        out += encoded + b"\x00"
        folder_offset += len(data)
    for raw, chunk in zip(raw_chunks, chunks):
        header = struct.pack("<HH", len(chunk), len(raw))
        checksum = _cab_checksum(chunk)
        checksum = _cab_checksum(header, checksum)
        out += struct.pack("<IHH", checksum, len(chunk), len(raw))
        out += chunk
    if len(out) != total_size:
        raise AssertionError("cabinet size mismatch")
    return bytes(out)


def parse_cab(data: bytes) -> Dict[str, bytes]:
    """Parse an uncompressed or MSZIP cabinet written by :func:`build_cab`."""
    if len(data) < 36 or data[:4] != b"MSCF":
        raise ValueError("not a cabinet file")
    total_size, coff_files = struct.unpack_from("<IxxxxI", data, 8)
    if total_size != len(data):
        raise ValueError("cabinet size field does not match the data")
    minor, major, folders, files, flags, set_id, cab_index = struct.unpack_from("<BBHHHHH", data, 24)
    if major != 1:
        raise ValueError("unsupported cabinet version")
    if folders != 1:
        raise ValueError("only single-folder cabinets are supported")
    folder_offset, block_count, compression = struct.unpack_from("<IHH", data, 36)
    compression_method = compression & 0x0F
    pos = 44
    file_rows: List[Tuple[int, int, int, str]] = []
    for _ in range(files):
        size, offset, folder_index, dos_date, dos_time, attrs = struct.unpack_from("<IIHHHH", data, pos)
        pos += 16
        end = data.index(b"\x00", pos)
        name = data[pos:end].decode("ascii")
        pos = end + 1
        if folder_index != 0:
            raise ValueError("multi-folder cabinets are not supported")
        file_rows.append((size, offset, folder_index, name))
    if pos != folder_offset:
        raise ValueError("file table offset mismatch")
    pos = folder_offset
    output = bytearray()
    for _ in range(block_count):
        checksum, compressed_size, uncompressed_size = struct.unpack_from("<IHH", data, pos)
        pos += 8
        block = data[pos:pos + compressed_size]
        pos += compressed_size
        expected = _cab_checksum(struct.pack("<HH", compressed_size, uncompressed_size), _cab_checksum(block))
        if checksum != expected:
            raise ValueError("cabinet block checksum mismatch")
        if compression_method == 0:
            if compressed_size != uncompressed_size:
                raise ValueError("stored cabinet block size mismatch")
            output += block
        elif compression_method == 1:
            if block[:2] != b"CK":
                raise ValueError("MSZIP block marker missing")
            output += zlib.decompress(block[2:], -zlib.MAX_WBITS)
        else:
            raise ValueError(f"unsupported cabinet compression method {compression_method}")
    result: Dict[str, bytes] = {}
    for size, offset, _, name in file_rows:
        result[name] = bytes(output[offset:offset + size])
    return result


# ---------------------------------------------------------------------------
# Compound File Binary (CFB) writer and reader
# ---------------------------------------------------------------------------

@dataclass
class _CfbEntry:
    name: str
    data: bytes
    start_sector: int = CFB_ENDOFCHAIN
    size: int = 0
    is_mini: bool = False
    mini_start: int = 0


def _pad_to(data: bytes, size: int) -> bytes:
    remainder = len(data) % size
    if remainder == 0:
        return data
    return data + b"\x00" * (size - remainder)


def _cfb_name_key(name: str) -> Tuple[int, str]:
    return (len(name), name.upper())


def _build_sibling_tree(entries: List[_CfbEntry]) -> Tuple[int, Dict[int, int], Dict[int, int], Dict[int, int]]:
    """Build a red-black sibling tree for directory entries 1..N.

    Returns the root entry index, the left/right child maps and the colour map
    (0 = red, 1 = black). The compound-file format requires the sibling tree
    to be ordered by name length and uppercase name.
    """
    order = sorted(range(len(entries)), key=lambda index: _cfb_name_key(entries[index].name))
    left: Dict[int, int] = {}
    right: Dict[int, int] = {}
    parent: Dict[int, int] = {}
    colour: Dict[int, int] = {}
    root: Optional[int] = None

    def is_red(node: Optional[int]) -> bool:
        return node is not None and colour.get(node, 1) == 0

    def rotate_left(x: int) -> None:
        nonlocal root
        y = right[x]
        right[x] = left.get(y, -1)
        if right[x] != -1:
            parent[right[x]] = x
        parent[y] = parent.get(x, -1)
        if parent.get(x, -1) == -1:
            root = y
        elif x == left.get(parent[x], -2):
            left[parent[x]] = y
        else:
            right[parent[x]] = y
        left[y] = x
        parent[x] = y

    def rotate_right(y: int) -> None:
        nonlocal root
        x = left[y]
        left[y] = right.get(x, -1)
        if left[y] != -1:
            parent[left[y]] = y
        parent[x] = parent.get(y, -1)
        if parent.get(y, -1) == -1:
            root = x
        elif y == right.get(parent[y], -2):
            right[parent[y]] = x
        else:
            left[parent[y]] = x
        right[x] = y
        parent[y] = x

    for index in order:
        parent[index] = -1
        left[index] = -1
        right[index] = -1
        colour[index] = 0
        previous = -1
        current = root
        while current is not None:
            previous = current
            if _cfb_name_key(entries[index].name) < _cfb_name_key(entries[current].name):
                current = left.get(current, -1)
                if current == -1:
                    left[previous] = index
                    current = None
            else:
                current = right.get(current, -1)
                if current == -1:
                    right[previous] = index
                    current = None
        parent[index] = previous
        if previous == -1:
            root = index
        node = index
        while node != root and is_red(parent.get(node)):
            grandparent = parent.get(parent[node], -1)
            if parent.get(node) == left.get(grandparent, -2):
                uncle = right.get(grandparent, -1)
                if is_red(uncle):
                    colour[parent[node]] = 1
                    colour[uncle] = 1
                    colour[grandparent] = 0
                    node = grandparent
                else:
                    if node == right.get(parent[node], -2):
                        node = parent[node]
                        rotate_left(node)
                    colour[parent[node]] = 1
                    colour[grandparent] = 0
                    rotate_right(grandparent)
            else:
                uncle = left.get(grandparent, -1)
                if is_red(uncle):
                    colour[parent[node]] = 1
                    colour[uncle] = 1
                    colour[grandparent] = 0
                    node = grandparent
                else:
                    if node == left.get(parent[node], -2):
                        node = parent[node]
                        rotate_right(node)
                    colour[parent[node]] = 1
                    colour[grandparent] = 0
                    rotate_left(grandparent)
        colour[root] = 1
    assert root is not None
    result_left = {index + 1: (left[index] + 1 if left.get(index, -1) >= 0 else CFB_FREESECT) for index in range(len(entries))}
    result_right = {index + 1: (right[index] + 1 if right.get(index, -1) >= 0 else CFB_FREESECT) for index in range(len(entries))}
    result_colour = {index + 1: (1 if colour.get(index, 1) == 1 else 0) for index in range(len(entries))}
    return root + 1, result_left, result_right, result_colour


def write_cfb(streams: Dict[str, bytes], root_clsid: Optional[bytes] = None) -> bytes:
    """Write a version-3 OLE compound file containing ``streams``."""
    entries: List[_CfbEntry] = [
        _CfbEntry(name, data) for name, data in sorted(streams.items(), key=lambda item: (len(item[0]), item[0].lower(), item[0]))
    ]
    names = [entry.name for entry in entries]
    if len(set(names)) != len(names):
        raise ValueError("duplicate stream name")
    for name in names:
        if len(name.encode("utf-16le")) > 62:
            raise ValueError(f"stream name too long: {name!r}")

    # Mini stream layout.
    mini_data = bytearray()
    mini_fat_entries: List[int] = []
    for entry in entries:
        entry.size = len(entry.data)
        if 0 < entry.size < CFB_MINI_CUTOFF:
            entry.is_mini = True
            entry.mini_start = len(mini_data) // CFB_MINI_SECTOR_SIZE
            mini_data += _pad_to(entry.data, CFB_MINI_SECTOR_SIZE)
            sectors = (entry.size + CFB_MINI_SECTOR_SIZE - 1) // CFB_MINI_SECTOR_SIZE
            start = entry.mini_start
            for index in range(sectors):
                mini_fat_entries.append(start + index + 1 if index + 1 < sectors else CFB_ENDOFCHAIN)
    mini_stream = bytes(mini_data)
    mini_fat_bytes = b""
    if mini_fat_entries:
        padded_entries = mini_fat_entries + [CFB_FREESECT] * ((128 - len(mini_fat_entries) % 128) % 128)
        mini_fat_bytes = struct.pack(f"<{len(padded_entries)}I", *padded_entries)

    # Regular stream layout: mini stream container first, then large streams.
    fat_chain: List[int] = []
    sector_payloads: List[bytes] = []
    mini_stream_start = CFB_ENDOFCHAIN
    if mini_stream:
        mini_stream_start = len(sector_payloads)
        sectors = (len(mini_stream) + CFB_SECTOR_SIZE - 1) // CFB_SECTOR_SIZE
        for index in range(sectors):
            sector_payloads.append(mini_stream[index * CFB_SECTOR_SIZE:(index + 1) * CFB_SECTOR_SIZE].ljust(CFB_SECTOR_SIZE, b"\x00"))
            fat_chain.append(mini_stream_start + index + 1 if index + 1 < sectors else CFB_ENDOFCHAIN)
    for entry in entries:
        if entry.is_mini or entry.size == 0:
            continue
        entry.start_sector = len(sector_payloads)
        sectors = (entry.size + CFB_SECTOR_SIZE - 1) // CFB_SECTOR_SIZE
        for index in range(sectors):
            sector_payloads.append(entry.data[index * CFB_SECTOR_SIZE:(index + 1) * CFB_SECTOR_SIZE].ljust(CFB_SECTOR_SIZE, b"\x00"))
            fat_chain.append(entry.start_sector + index + 1 if index + 1 < sectors else CFB_ENDOFCHAIN)

    # Directory entries: root first, then streams in name order.
    directory_count = 1 + len(entries)
    directory_sectors = (directory_count * 128 + CFB_SECTOR_SIZE - 1) // CFB_SECTOR_SIZE
    directory_start = len(sector_payloads)
    for index in range(directory_sectors):
        sector_payloads.append(b"\x00" * CFB_SECTOR_SIZE)
        fat_chain.append(directory_start + index + 1 if index + 1 < directory_sectors else CFB_ENDOFCHAIN)

    # Mini FAT sectors.
    mini_fat_sectors = len(mini_fat_bytes) // CFB_SECTOR_SIZE
    mini_fat_start = CFB_ENDOFCHAIN
    if mini_fat_sectors:
        mini_fat_start = len(sector_payloads)
        for index in range(mini_fat_sectors):
            sector_payloads.append(mini_fat_bytes[index * CFB_SECTOR_SIZE:(index + 1) * CFB_SECTOR_SIZE])
            fat_chain.append(mini_fat_start + index + 1 if index + 1 < mini_fat_sectors else CFB_ENDOFCHAIN)

    base_sectors = len(sector_payloads)
    # Solve the FAT/DIFAT layout until the FAT sector count is stable.
    fat_count = 1
    while True:
        difat_count = 0 if fat_count <= 109 else (fat_count - 109 + 126) // 127
        total_sectors = base_sectors + fat_count + difat_count
        needed = (total_sectors + 127) // 128
        if needed == fat_count:
            break
        fat_count = max(needed, fat_count + 1 if needed < fat_count else needed)
    difat_count = 0 if fat_count <= 109 else (fat_count - 109 + 126) // 127
    total_sectors = base_sectors + fat_count + difat_count
    fat_start = base_sectors
    difat_start = base_sectors + fat_count

    # FAT entries: data chains, then FAT and DIFAT sector markers.
    fat = list(fat_chain) + [CFB_FREESECT] * (total_sectors - len(fat_chain))
    for sector in range(fat_start, fat_start + fat_count):
        fat[sector] = CFB_FATSECT
    for sector in range(difat_start, difat_start + difat_count):
        fat[sector] = CFB_DIFSECT
    fat_bytes = struct.pack(f"<{len(fat)}I", *fat).ljust(fat_count * CFB_SECTOR_SIZE, b"\x00")
    if len(fat_bytes) != fat_count * CFB_SECTOR_SIZE:
        raise AssertionError("FAT does not fit its sectors")
    for index in range(fat_count):
        sector_payloads.append(fat_bytes[index * CFB_SECTOR_SIZE:(index + 1) * CFB_SECTOR_SIZE])

    # Directory stream bytes.
    def directory_entry(
        name: str,
        obj_type: int,
        left: int,
        right: int,
        child: int,
        clsid: bytes,
        start: int,
        size: int,
        colour: int = 1,
    ) -> bytes:
        encoded = name.encode("utf-16le") + b"\x00\x00"
        if len(encoded) > 64:
            raise ValueError(f"directory entry name too long: {name!r}")
        block = bytearray(128)
        block[0:len(encoded)] = encoded
        struct.pack_into("<HBBIII", block, 64, len(encoded), obj_type, colour, left, right, child)
        block[80:96] = clsid
        struct.pack_into("<IQQIQ", block, 96, 0, 0, 0, start, size)
        # State bits at offset 96, timestamps 100/108, start sector 116, size 120.
        # The single struct above packs state, creation, modified, start and size.
        return bytes(block)

    root_child, left_slots, right_slots, colour_slots = _build_sibling_tree(entries)
    directory = bytearray()
    directory += directory_entry(
        "Root Entry",
        5,
        CFB_FREESECT,
        CFB_FREESECT,
        root_child,
        root_clsid if root_clsid is not None else guid_bytes("{" + MSI_PACKAGE_CLSID + "}"),
        mini_stream_start,
        len(mini_stream),
    )
    for index, entry in enumerate(entries, start=1):
        start = entry.mini_start if entry.is_mini else entry.start_sector
        directory += directory_entry(
            entry.name,
            2,
            left_slots.get(index, CFB_FREESECT),
            right_slots.get(index, CFB_FREESECT),
            CFB_FREESECT,
            b"\x00" * 16,
            start,
            entry.size,
            colour_slots.get(index, 1),
        )
    directory = _pad_to(bytes(directory), CFB_SECTOR_SIZE)
    for index in range(directory_sectors):
        sector_payloads[directory_start + index] = directory[index * CFB_SECTOR_SIZE:(index + 1) * CFB_SECTOR_SIZE]

    # DIFAT sectors.
    fat_ids = list(range(fat_start, fat_start + fat_count))
    header_difat = fat_ids[:109] + [CFB_FREESECT] * (109 - min(len(fat_ids), 109))
    if difat_count:
        remaining = fat_ids[109:]
        per_sector = 127
        for index in range(difat_count):
            chunk = remaining[index * per_sector:(index + 1) * per_sector]
            chunk = chunk + [CFB_FREESECT] * (per_sector - len(chunk))
            next_sector = difat_start + index + 1 if index + 1 < difat_count else CFB_ENDOFCHAIN
            sector_payloads.append(struct.pack(f"<{per_sector}I", *chunk) + struct.pack("<I", next_sector))

    header = bytearray(512)
    header[0:8] = CFB_SIGNATURE
    header[8:24] = b"\x00" * 16
    struct.pack_into("<HHHHH", header, 24, 0x003E, 3, 0xFFFE, 9, 6)
    struct.pack_into("<I", header, 40, 0)
    struct.pack_into("<I", header, 44, fat_count)
    struct.pack_into("<I", header, 48, directory_start)
    struct.pack_into("<I", header, 52, 0)
    struct.pack_into("<I", header, 56, CFB_MINI_CUTOFF)
    struct.pack_into("<I", header, 60, mini_fat_start)
    struct.pack_into("<I", header, 64, mini_fat_sectors)
    struct.pack_into("<I", header, 68, difat_start if difat_count else CFB_ENDOFCHAIN)
    struct.pack_into("<I", header, 72, difat_count)
    struct.pack_into("<109I", header, 76, *header_difat)

    if len(sector_payloads) != total_sectors:
        raise AssertionError(f"sector count mismatch: {len(sector_payloads)} != {total_sectors}")
    return bytes(header) + b"".join(sector_payloads)


class CfbReader:
    """Minimal reader for version-3 compound files written by :func:`write_cfb`."""

    def __init__(self, data: bytes):
        if len(data) < 512 or data[:8] != CFB_SIGNATURE:
            raise ValueError("not an OLE compound file")
        self.data = data
        minor, major, byte_order, sector_shift, mini_shift = struct.unpack_from("<HHHHH", data, 24)
        if major not in (3, 4) or sector_shift not in (9, 12) or mini_shift != 6 or byte_order != 0xFFFE:
            raise ValueError("unsupported compound file header")
        if (major == 3 and sector_shift != 9) or (major == 4 and sector_shift != 12):
            raise ValueError("compound file sector shift disagrees with its version")
        self.sector_size = 1 << sector_shift
        self.mini_sector_size = 1 << mini_shift
        self.fat_count = struct.unpack_from("<I", data, 44)[0]
        self.directory_start = struct.unpack_from("<I", data, 48)[0]
        self.mini_cutoff = struct.unpack_from("<I", data, 56)[0]
        self.mini_fat_start = struct.unpack_from("<I", data, 60)[0]
        self.mini_fat_count = struct.unpack_from("<I", data, 64)[0]
        self.difat_start = struct.unpack_from("<I", data, 68)[0]
        self.difat_count = struct.unpack_from("<I", data, 72)[0]
        self.difat = list(struct.unpack_from("<109I", data, 76))
        self.fat: List[int] = []
        self._load_fat()
        self.entries: List[dict] = []
        self._load_directory()
        root = self.entries[0]
        self.mini_stream = self._read_regular_chain(root["start"], root["size"])
        self.mini_fat: List[int] = []
        if self.mini_fat_count:
            bytes_value = self._read_regular_chain(self.mini_fat_start, self.mini_fat_count * self.sector_size)
            self.mini_fat = list(struct.unpack(f"<{len(bytes_value) // 4}I", bytes_value))
        self.streams: Dict[str, bytes] = {}
        for entry in self.entries[1:]:
            if entry["type"] != 2:
                continue
            self.streams[entry["name"]] = self._read_entry(entry)

    def _sector(self, sector: int) -> bytes:
        offset = (sector + 1) * self.sector_size
        return self.data[offset:offset + self.sector_size]

    def _load_fat(self) -> None:
        fat_sector_ids = [sector for sector in self.difat if sector != CFB_FREESECT]
        if self.difat_count:
            sector = self.difat_start
            seen = set()
            remaining = max(self.fat_count - 109, 0)
            while sector not in (CFB_ENDOFCHAIN, CFB_FREESECT) and sector not in seen and len(fat_sector_ids) < self.fat_count:
                seen.add(sector)
                payload = self._sector(sector)
                values = list(struct.unpack(f"<{self.sector_size // 4}I", payload))
                take = min(127, self.fat_count - len(fat_sector_ids))
                fat_sector_ids.extend(values[:take])
                sector = values[-1]
        if len(fat_sector_ids) < self.fat_count:
            raise ValueError("FAT sector table is incomplete")
        self.fat = []
        for sector in fat_sector_ids[:self.fat_count]:
            values = self._sector(sector)
            self.fat.extend(struct.unpack(f"<{self.sector_size // 4}I", values))

    def _chain(self, start: int, table: Sequence[int], limit: Optional[int] = None) -> List[int]:
        chain: List[int] = []
        sector = start
        seen = set()
        while sector not in (CFB_ENDOFCHAIN, CFB_FREESECT):
            if sector in seen or sector >= len(table):
                raise ValueError("corrupt sector chain")
            seen.add(sector)
            chain.append(sector)
            sector = table[sector]
            if limit is not None and len(chain) >= limit:
                break
        return chain

    def _read_regular_chain(self, start: int, size: int) -> bytes:
        if size == 0:
            return b""
        sectors = self._chain(start, self.fat)
        data = b"".join(self._sector(sector) for sector in sectors)
        return data[:size]

    def _read_entry(self, entry: dict) -> bytes:
        size = entry["size"]
        if size == 0:
            return b""
        if size < self.mini_cutoff:
            sectors = self._chain(entry["start"], self.mini_fat)
            data = b"".join(
                self.mini_stream[sector * self.mini_sector_size:(sector + 1) * self.mini_sector_size]
                for sector in sectors
            )
            return data[:size]
        return self._read_regular_chain(entry["start"], size)

    def _load_directory(self) -> None:
        sectors = self._chain(self.directory_start, self.fat)
        raw = b"".join(self._sector(sector) for sector in sectors)
        for offset in range(0, len(raw), 128):
            block = raw[offset:offset + 128]
            name_length = struct.unpack_from("<H", block, 64)[0]
            if name_length < 2 or name_length > 64:
                continue
            obj_type = block[66]
            if obj_type == 0:
                continue
            name = block[:name_length - 2].decode("utf-16le")
            left, right, child = struct.unpack_from("<III", block, 68)
            start = struct.unpack_from("<I", block, 116)[0]
            size = struct.unpack_from("<Q", block, 120)[0]
            self.entries.append(
                {
                    "name": name,
                    "type": obj_type,
                    "left": left,
                    "right": right,
                    "child": child,
                    "start": start,
                    "size": size,
                }
            )
        if not self.entries or self.entries[0]["type"] != 5:
            raise ValueError("compound file has no root entry")


# ---------------------------------------------------------------------------
# MSI string pool, table streams, summary information
# ---------------------------------------------------------------------------

# Column definitions use the type bits stored in the _Columns table.  Values
# match the Windows Installer database schema.
@dataclass(frozen=True)
class ColumnDef:
    name: str
    type_bits: int

    @property
    def is_string(self) -> bool:
        return bool(self.type_bits & 0x0800) and not self.is_binary

    @property
    def is_binary(self) -> bool:
        return (self.type_bits & ~0x1000) == 0x0900

    @property
    def width(self) -> int:
        if self.is_binary or self.is_string:
            return 2
        size = self.type_bits & 0xFF
        return 4 if size == 4 else 2

    @property
    def primary_key(self) -> bool:
        return bool(self.type_bits & 0x2000)


_ID = 11592  # Identifier, char(72), primary key
_ID_OPT = 7496
_STR = 4095
_INT16 = 1282
_INT16_KEY = 9474

SCHEMAS: Dict[str, List[ColumnDef]] = {
    "_Tables": [ColumnDef("Name", 11584)],
    "_Columns": [
        ColumnDef("Table", 11584),
        ColumnDef("Number", 9474),
        ColumnDef("Name", 3392),
        ColumnDef("Type", 1282),
    ],
    "Property": [ColumnDef("Property", _ID), ColumnDef("Value", 3840)],
    "Directory": [
        ColumnDef("Directory", _ID),
        ColumnDef("Directory_Parent", _ID_OPT),
        ColumnDef("DefaultDir", _STR),
    ],
    "Component": [
        ColumnDef("Component", _ID),
        ColumnDef("ComponentId", 7462),
        ColumnDef("Directory_", 3400),
        ColumnDef("Attributes", _INT16),
        ColumnDef("Condition", 7679),
        ColumnDef("KeyPath", _ID_OPT),
    ],
    "File": [
        ColumnDef("File", _ID),
        ColumnDef("Component_", 3400),
        ColumnDef("FileName", _STR),
        ColumnDef("FileSize", 260),
        ColumnDef("Version", _ID_OPT),
        ColumnDef("Language", 7444),
        ColumnDef("Attributes", 5378),
        ColumnDef("Sequence", _INT16),
    ],
    "Feature": [
        ColumnDef("Feature", 11558),
        ColumnDef("Feature_Parent", 7462),
        ColumnDef("Title", 8000),
        ColumnDef("Description", 8191),
        ColumnDef("Display", 5378),
        ColumnDef("Level", _INT16),
        ColumnDef("Directory_", _ID_OPT),
        ColumnDef("Attributes", _INT16),
    ],
    "FeatureComponents": [
        ColumnDef("Feature_", 11558),
        ColumnDef("Component_", _ID),
    ],
    "Media": [
        ColumnDef("DiskId", _INT16_KEY),
        ColumnDef("LastSequence", _INT16),
        ColumnDef("DiskPrompt", 8000),
        ColumnDef("Cabinet", 7679),
        ColumnDef("VolumeLabel", 7456),
        ColumnDef("Source", _ID_OPT),
    ],
    "Registry": [
        ColumnDef("Registry", _ID),
        ColumnDef("Root", _INT16),
        ColumnDef("Key", _STR),
        ColumnDef("Name", 8191),
        ColumnDef("Value", 7936),
        ColumnDef("Component_", 3400),
    ],
    "Shortcut": [
        ColumnDef("Shortcut", _ID),
        ColumnDef("Directory_", 3400),
        ColumnDef("Name", 3968),
        ColumnDef("Component_", 3400),
        ColumnDef("Target", 3400),
        ColumnDef("Arguments", 7679),
        ColumnDef("Description", 8191),
        ColumnDef("Hotkey", 5378),
        ColumnDef("Icon_", _ID_OPT),
        ColumnDef("IconIndex", 5378),
        ColumnDef("ShowCmd", 5378),
        ColumnDef("WkDir", _ID_OPT),
    ],
    "CustomAction": [
        ColumnDef("Action", _ID),
        ColumnDef("Type", _INT16),
        ColumnDef("Source", _ID_OPT),
        ColumnDef("Target", 7679),
    ],
    "InstallExecuteSequence": [
        ColumnDef("Action", _ID),
        ColumnDef("Condition", 7679),
        ColumnDef("Sequence", 5378),
    ],
    "InstallUISequence": [
        ColumnDef("Action", _ID),
        ColumnDef("Condition", 7679),
        ColumnDef("Sequence", 5378),
    ],
    "Binary": [ColumnDef("Name", _ID), ColumnDef("Data", 2304)],
    "Icon": [ColumnDef("Name", _ID), ColumnDef("Data", 2304)],
    "LaunchCondition": [ColumnDef("Condition", 11775), ColumnDef("Description", _STR)],
    "Upgrade": [
        ColumnDef("UpgradeCode", 7462),
        ColumnDef("VersionMin", 7679),
        ColumnDef("VersionMax", 7679),
        ColumnDef("Language", 7679),
        ColumnDef("Attributes", _INT16_KEY),
        ColumnDef("Remove", 7679),
        ColumnDef("ActionProperty", _ID),
    ],
}


@dataclass
class MsiTable:
    name: str
    columns: List[ColumnDef]
    rows: List[Dict[str, object]] = field(default_factory=list)


class MsiDatabase:
    """Build an MSI database from tables and auxiliary streams."""

    def __init__(self) -> None:
        self.tables: Dict[str, MsiTable] = {}
        self.streams: Dict[str, bytes] = {}
        self.summary: Optional[bytes] = None

    def add_table(self, name: str, rows: Iterable[Dict[str, object]]) -> None:
        if name not in SCHEMAS:
            raise KeyError(f"unknown table schema: {name}")
        table = MsiTable(name=name, columns=list(SCHEMAS[name]))
        known = {column.name for column in table.columns}
        for row in rows:
            extra = set(row) - known
            if extra:
                raise ValueError(f"unknown columns for {name}: {sorted(extra)}")
            filled = {column.name: row.get(column.name) for column in table.columns}
            table.rows.append(filled)
        if table.rows:
            self.tables[name] = table

    def add_stream(self, name: str, data: bytes) -> None:
        self.streams[name] = data

    def _all_table_names(self) -> List[str]:
        # _Tables and _Columns are meta tables managed by Windows Installer;
        # the _Tables rows list the application tables only, as in packages
        # written by Windows Installer authoring tools.
        return sorted(self.tables)

    def _meta_rows(self) -> Tuple[List[Dict[str, object]], List[Dict[str, object]]]:
        table_rows = [{"Name": name} for name in self._all_table_names()]
        column_rows: List[Dict[str, object]] = []
        for table_name in self._all_table_names():
            columns = SCHEMAS[table_name]
            for number, column in enumerate(columns, start=1):
                column_rows.append(
                    {
                        "Table": table_name,
                        "Number": number,
                        "Name": column.name,
                        "Type": column.type_bits,
                    }
                )
        return table_rows, column_rows

    def build(self, summary: bytes, extra_streams: Optional[Dict[str, bytes]] = None) -> bytes:
        table_rows, column_rows = self._meta_rows()
        tables: Dict[str, MsiTable] = {
            "_Tables": MsiTable("_Tables", list(SCHEMAS["_Tables"]), table_rows),
            "_Columns": MsiTable("_Columns", list(SCHEMAS["_Columns"]), column_rows),
        }
        for name, table in self.tables.items():
            if table.rows:
                tables[name] = table

        # Collect strings and sort them so string IDs follow lexicographic order.
        strings: set[str] = set()
        for table in tables.values():
            for row in table.rows:
                for column in table.columns:
                    value = row.get(column.name)
                    if column.is_string and isinstance(value, str) and value != "":
                        strings.add(value)
        ordered = sorted(strings)
        string_ids = {value: index + 1 for index, value in enumerate(ordered)}
        refcounts = {value: 0 for value in ordered}
        for table in tables.values():
            for row in table.rows:
                for column in table.columns:
                    value = row.get(column.name)
                    if column.is_string and isinstance(value, str) and value:
                        refcounts[value] += 1

        # Sort rows by primary key values (string IDs order matches lexicographic order).
        def key_for(table: MsiTable, row: Dict[str, object]) -> Tuple[object, ...]:
            parts: List[object] = []
            for column in table.columns:
                if not column.primary_key:
                    continue
                value = row.get(column.name)
                if column.is_string:
                    parts.append(string_ids.get(value, 0) if isinstance(value, str) and value else 0)
                else:
                    parts.append(0 if value is None else int(value))
            return tuple(parts)

        for table in tables.values():
            if any(column.primary_key for column in table.columns):
                table.rows.sort(key=lambda row, table=table: key_for(table, row))

        streams: Dict[str, bytes] = {}
        for table in tables.values():
            streams[encode_stream_name(table.name, True)] = self._serialize_table(table, string_ids)
        data = b"".join(value.encode("utf-8") for value in ordered)
        pool = bytearray(struct.pack("<I", CODEPAGE_UTF8))
        for value in ordered:
            encoded = value.encode("utf-8")
            if len(encoded) > 0xFFFF:
                raise ValueError("string too long for the MSI string pool")
            pool += struct.pack("<HH", len(encoded), min(refcounts[value], 0xFFFF))
        streams[encode_stream_name("_StringData", True)] = data
        streams[encode_stream_name("_StringPool", True)] = bytes(pool)
        streams[SUMMARY_STREAM_NAME] = summary
        for name, payload in self.streams.items():
            streams[encode_stream_name(name, False)] = payload
        if extra_streams:
            for name, payload in extra_streams.items():
                streams[name] = payload
        return write_cfb(streams, root_clsid=guid_bytes("{" + MSI_PACKAGE_CLSID + "}"))

    def _serialize_table(self, table: MsiTable, string_ids: Dict[str, int]) -> bytes:
        if not table.rows:
            return b""
        column_data: List[bytes] = []
        for column in table.columns:
            cells = bytearray()
            for row in table.rows:
                value = row.get(column.name)
                if column.is_binary:
                    # Windows Installer reads 0 as "no stream"; a row whose
                    # stream exists stores 1.
                    cells += struct.pack("<H", 0 if value is None or value is False or value == 0 else 1)
                elif column.is_string:
                    if isinstance(value, str) and value != "":
                        cells += struct.pack("<H", string_ids[value])
                    else:
                        cells += struct.pack("<H", 0)
                else:
                    if value is None:
                        raw = 0
                    else:
                        number = int(value)
                        if column.width == 4:
                            raw = (number ^ 0x80000000) & 0xFFFFFFFF
                        else:
                            raw = (number ^ 0x8000) & 0xFFFF
                    cells += struct.pack("<I" if column.width == 4 else "<H", raw)
            column_data.append(bytes(cells))
        return b"".join(column_data)


def build_summary_info(
    version: str,
    package_code: str,
    platform: str = "x64",
    language: int = 1033,
    title: str = "Installation Database",
    author: str = "Formularly",
    comments: str = "Formularly installer database.",
    creating_app: str = "Formularly installer",
) -> bytes:
    """Build a Summary Information stream for an installation package."""
    properties: List[Tuple[int, object, int]] = []  # (pid, value, vt)
    properties.append((1, 1252, 2))  # Summary Information code page (VT_I2)
    properties.append((2, title, 30))
    properties.append((3, "Formularly installer", 30))
    properties.append((4, author, 30))
    properties.append((5, "Formularly, equation editor", 30))
    properties.append((6, comments, 30))
    properties.append((7, f"{platform};{language}", 30))
    properties.append((8, "Formularly", 30))
    properties.append((9, package_code, 30))
    properties.append((12, FIXED_FILETIME, 64))
    properties.append((13, FIXED_FILETIME, 64))
    properties.append((14, 200 if platform == "x64" else 500, 3))
    properties.append((15, 2, 3))  # compressed cabinet, long file names
    properties.append((18, creating_app, 30))
    properties.append((19, 2, 3))
    properties.sort(key=lambda item: item[0])
    section_offset = 48
    header_size = 8 + 8 * len(properties)
    value_bytes = bytearray()
    offsets: List[Tuple[int, int]] = []
    for pid, value, vt in properties:
        while (header_size + len(value_bytes)) % 4:
            value_bytes.append(0)
        offsets.append((pid, header_size + len(value_bytes)))
        if vt == 2:
            value_bytes += struct.pack("<Ih", 2, int(value))
        elif vt == 3:
            value_bytes += struct.pack("<Ii", 3, int(value))
        elif vt == 30:
            encoded = (str(value) + "\x00").encode("cp1252")
            value_bytes += struct.pack("<II", 30, len(encoded)) + encoded
        elif vt == 64:
            value_bytes += struct.pack("<IQ", 64, int(value))
        else:
            raise ValueError(f"unsupported property type {vt}")
    section_size = header_size + len(value_bytes)
    section = bytearray()
    section += struct.pack("<II", section_size, len(properties))
    for pid, offset in offsets:
        section += struct.pack("<II", pid, offset)
    section += value_bytes
    header = bytearray(48)
    struct.pack_into("<HHHH", header, 0, 0xFFFE, 0, 0x0206, 2)
    # CLSID (16 zero bytes), reserved section count 1.
    struct.pack_into("<I", header, 24, 1)
    header[28:44] = SUMMARY_FMTID
    struct.pack_into("<I", header, 44, section_offset)
    return bytes(header) + bytes(section)


# ---------------------------------------------------------------------------
# Short file names for the File and Directory tables
# ---------------------------------------------------------------------------

def short_name(name: str, used: Optional[set] = None) -> str:
    """Return an 8.3 short name if ``name`` is not already 8.3, else ``name``."""
    used = used if used is not None else set()
    if name in (".", ".."):
        return name
    upper = name.upper()
    invalid = set(' "+/:;<=>?[\\]|,~')
    if "." in upper:
        base, ext = upper.rsplit(".", 1)
    else:
        base, ext = upper, ""
    ext = "".join(ch for ch in ext if ch.isalnum())[:3]
    valid = (
        base
        and 1 <= len(base) <= 8
        and len(ext) <= 3
        and all(ch.isalnum() or ch in "_^$#!-" for ch in base)
        and all(ch.isalnum() for ch in ext)
        and not any(ch in invalid for ch in name)
        and name == name.strip()
        and len(base.split(".")) == 1
    )
    if valid:
        candidate = base + ("." + ext if ext else "")
        if candidate not in used:
            used.add(candidate)
            return name
    cleaned = "".join(ch for ch in base if ch.isalnum()) or "FILE"
    prefix = cleaned[:6]
    for number in range(1, 1000):
        candidate_base = f"{prefix}~{number}"[:8]
        candidate = candidate_base + ("." + ext if ext else "")
        if candidate not in used:
            used.add(candidate)
            return candidate + "|" + name
    raise ValueError(f"cannot create a unique short name for {name!r}")


def file_name_column(long_name: str, used: set) -> str:
    value = short_name(long_name, used)
    if "|" in value:
        return value
    return value


def directory_default_dir(long_name: str, used: Optional[set] = None) -> str:
    value = short_name(long_name, used if used is not None else set())
    return value


# ---------------------------------------------------------------------------
# Reading and validating an MSI file
# ---------------------------------------------------------------------------

@dataclass
class MsiPackage:
    path: Optional[Path]
    raw: bytes
    streams: Dict[str, bytes]
    tables: Dict[str, List[Dict[str, object]]]
    summary: Dict[str, object]
    cab: Dict[str, bytes]

    def table(self, name: str) -> List[Dict[str, object]]:
        return self.tables.get(name, [])


def _read_summary_info(data: bytes) -> Dict[str, object]:
    if len(data) < 48:
        raise ValueError("summary stream too short")
    bom, version, os_version, os_kind = struct.unpack_from("<HHHH", data, 0)
    if bom != 0xFFFE:
        raise ValueError("invalid summary byte order")
    if data[28:44] != SUMMARY_FMTID:
        raise ValueError("invalid summary format id")
    section_offset = struct.unpack_from("<I", data, 44)[0]
    section_size, count = struct.unpack_from("<II", data, section_offset)
    offsets: Dict[int, int] = {}
    for index in range(count):
        pid, offset = struct.unpack_from("<II", data, section_offset + 8 + index * 8)
        offsets[pid] = section_offset + offset
    codepage = 1252
    if 1 in offsets:
        vt, value = struct.unpack_from("<Ih", data, offsets[1])
        if vt != 2:
            raise ValueError("invalid summary codepage type")
        codepage = value
    properties: Dict[int, object] = {}
    for pid, offset in offsets.items():
        vt = struct.unpack_from("<I", data, offset)[0]
        if vt == 2:
            properties[pid] = struct.unpack_from("<h", data, offset + 4)[0]
        elif vt == 3:
            properties[pid] = struct.unpack_from("<i", data, offset + 4)[0]
        elif vt == 30:
            length = struct.unpack_from("<I", data, offset + 4)[0]
            payload = data[offset + 8:offset + 8 + max(length - 1, 0)]
            encoding = "utf-8" if codepage == 65001 else "cp1252"
            properties[pid] = payload.decode(encoding, "replace")
        elif vt == 64:
            properties[pid] = struct.unpack_from("<Q", data, offset + 4)[0]
        else:
            properties[pid] = None
    return {
        "bom": bom,
        "version": version,
        "os_version": os_version,
        "os": os_kind,
        "codepage": codepage,
        "properties": properties,
        "template": properties.get(7),
        "revision": properties.get(9),
        "page_count": properties.get(14),
        "word_count": properties.get(15),
        "title": properties.get(2),
        "author": properties.get(4),
        "application": properties.get(18),
    }


def read_msi(data_or_path) -> MsiPackage:
    if isinstance(data_or_path, (str, Path)):
        path = Path(data_or_path)
        raw = path.read_bytes()
    else:
        path = None
        raw = bytes(data_or_path)
    cfb = CfbReader(raw)
    streams = cfb.streams
    summary_data = streams.get(SUMMARY_STREAM_NAME)
    if summary_data is None:
        raise ValueError("summary information stream is missing")
    summary = _read_summary_info(summary_data)

    def table_stream(name: str) -> Optional[bytes]:
        return streams.get(encode_stream_name(name, True))

    tables_raw = table_stream("_Tables")
    columns_raw = table_stream("_Columns")
    if tables_raw is None or columns_raw is None:
        raise ValueError("_Tables or _Columns stream is missing")

    pool_raw = table_stream("_StringPool")
    data_raw = table_stream("_StringData")
    if pool_raw is None or data_raw is None:
        raise ValueError("string pool streams are missing")
    codepage = struct.unpack_from("<I", pool_raw, 0)[0] & 0x7FFFFFFF
    if codepage != CODEPAGE_UTF8:
        raise ValueError(f"unsupported string codepage {codepage}")
    strings: List[str] = []
    offset = 0
    pos = 4
    while pos + 4 <= len(pool_raw):
        length, refs = struct.unpack_from("<HH", pool_raw, pos)
        pos += 4
        if length == 0 and refs > 0:
            length = struct.unpack_from("<I", pool_raw, pos)[0]
            pos += 4
        strings.append(data_raw[offset:offset + length].decode("utf-8"))
        offset += length
    if offset > len(data_raw):
        raise ValueError("string data is truncated")

    def read_table(name: str, columns: List[ColumnDef], raw: bytes) -> List[Dict[str, object]]:
        row_size = sum(column.width for column in columns)
        if row_size == 0:
            return []
        if len(raw) % row_size:
            raise ValueError(f"table {name} has a truncated row")
        count = len(raw) // row_size
        rows: List[Dict[str, object]] = [dict() for _ in range(count)]
        offset = 0
        for column in columns:
            for row_index in range(count):
                if column.is_binary:
                    raw_value = struct.unpack_from("<H", raw, offset)[0]
                    offset += 2
                    value: object = raw_value
                elif column.is_string:
                    ref = struct.unpack_from("<H", raw, offset)[0]
                    offset += 2
                    value = strings[ref - 1] if 0 < ref <= len(strings) else None
                else:
                    if column.width == 4:
                        raw_value = struct.unpack_from("<I", raw, offset)[0]
                        offset += 4
                        value = None if raw_value == 0 else raw_value ^ 0x80000000
                    else:
                        raw_value = struct.unpack_from("<H", raw, offset)[0]
                        offset += 2
                        value = None if raw_value == 0 else raw_value ^ 0x8000
                rows[row_index][column.name] = value
        return rows

    column_rows = read_table("_Columns", SCHEMAS["_Columns"], columns_raw)
    table_rows = read_table("_Tables", SCHEMAS["_Tables"], tables_raw)
    table_names = [str(row["Name"]) for row in table_rows if row.get("Name")]
    columns_by_table: Dict[str, List[ColumnDef]] = {}
    for row in column_rows:
        table_name = str(row["Table"])
        columns_by_table.setdefault(table_name, []).append((int(row["Number"]), ColumnDef(str(row["Name"]), int(row["Type"]))))  # type: ignore[arg-type]
    tables: Dict[str, List[Dict[str, object]]] = {
        "_Tables": table_rows,
        "_Columns": column_rows,
    }
    for name in table_names:
        specs = sorted(columns_by_table.get(name, []), key=lambda item: item[0])
        columns = [column for _, column in specs]
        raw = table_stream(name)
        tables[name] = read_table(name, columns, raw) if raw is not None else []

    # Embedded cabinet, if present.
    cab_files: Dict[str, bytes] = {}
    media = tables.get("Media", [])
    if media:
        cabinet = str(media[0].get("Cabinet") or "")
        if cabinet.startswith("#"):
            stream = streams.get(encode_stream_name(cabinet[1:], False))
            if stream is None:
                raise ValueError("embedded cabinet stream is missing")
            cab_files = parse_cab(stream)
        elif cabinet:
            raise ValueError("external cabinets are not supported")
    # Payload streams (Binary, Icon) live in separate OLE streams.
    for table_name in ("Binary", "Icon"):
        for row in tables.get(table_name, []):
            key = row.get("Name")
            if key:
                stream_name = encode_stream_name(f"{table_name}.{key}", False)
                if stream_name not in streams:
                    raise ValueError(f"missing {table_name} payload stream for {key}")
                if not row.get("Data"):
                    raise ValueError(f"{table_name} row {key} does not mark its stream; Windows Installer would find no data")
    return MsiPackage(path=path, raw=raw, streams=streams, tables=tables, summary=summary, cab=cab_files)


def _is_uninstall_only_condition(condition: str) -> bool:
    """True only for an uninstall-all condition that skips major upgrades.

    Windows Installer condition symbol names and plain string values are case
    sensitive (Conditional Statement Syntax), so the property names and "ALL"
    must match exactly.
    """
    compact = " ".join(str(condition or "").split())
    return re.fullmatch(
        r'REMOVE\s*=\s*"ALL"\s+AND\s+NOT\s+UPGRADINGPRODUCTCODE',
        compact,
    ) is not None


def validate_remove_data_action(
    tables: Dict[str, List[Dict[str, object]]],
    streams: Dict[str, bytes],
) -> List[str]:
    """Check the deferred, impersonated local data cleanup custom action.

    The action must be a DLL in the Binary table (type 1) with the in-script
    (deferred) flag, without the no-impersonation flag, so the execution
    script runs it as the installing user after RemoveFiles. Its
    CustomActionData comes from an immediate type 51 action with its name.
    """
    problems: List[str] = []
    custom_actions = tables.get("CustomAction") or []
    actions = {str(row["Action"]): row for row in custom_actions}
    sequence_rows = tables.get("InstallExecuteSequence") or []
    sequence = {str(row["Action"]): int(row["Sequence"] or 0) for row in sequence_rows}
    conditions = {str(row["Action"]): str(row.get("Condition") or "") for row in sequence_rows}
    ui_actions = {str(row["Action"]) for row in (tables.get("InstallUISequence") or [])}
    binary_rows = tables.get("Binary") or []
    binary_keys = {str(row["Name"]) for row in binary_rows}

    row = actions.get(REMOVE_DATA_ACTION)
    if row is None:
        return [f"CustomAction table is missing {REMOVE_DATA_ACTION}"]
    action_type = int(row.get("Type") or 0)
    basic = action_type & CUSTOM_ACTION_BASIC_MASK
    if basic != CUSTOM_ACTION_TYPE_DLL:
        problems.append(
            f"{REMOVE_DATA_ACTION} must be a DLL custom action from the Binary table (type 1), not basic type {basic}"
        )
    if not (action_type & CUSTOM_ACTION_IN_SCRIPT):
        problems.append(
            f"{REMOVE_DATA_ACTION} must be deferred (msidbCustomActionTypeInScript 0x400), not an immediate custom action"
        )
    if action_type & CUSTOM_ACTION_NO_IMPERSONATE:
        problems.append(
            f"{REMOVE_DATA_ACTION} must run as the installing user (msidbCustomActionTypeNoImpersonate 0x800 must not be set)"
        )
    if action_type & (CUSTOM_ACTION_ROLLBACK | CUSTOM_ACTION_COMMIT):
        problems.append(f"{REMOVE_DATA_ACTION} must be a deferred custom action, not a rollback or commit action")
    source = str(row.get("Source") or "")
    if source not in binary_keys:
        problems.append(f"{REMOVE_DATA_ACTION} source {source!r} is not a Binary table key")
    stream_name = encode_stream_name("Binary." + source, False)
    if not streams.get(stream_name):
        problems.append(f"{REMOVE_DATA_ACTION} has no Binary payload stream for {source!r}")
    target = str(row.get("Target") or "").strip()
    if not target:
        problems.append(f"{REMOVE_DATA_ACTION} must name its DLL entry point in Target")

    action_sequence = sequence.get(REMOVE_DATA_ACTION)
    if action_sequence is None:
        problems.append(f"{REMOVE_DATA_ACTION} is not in InstallExecuteSequence")
    else:
        if REMOVE_DATA_ACTION in ui_actions:
            problems.append(f"{REMOVE_DATA_ACTION} must not be in InstallUISequence")
        if not (sequence.get("InstallInitialize", 0) < action_sequence < sequence.get("InstallFinalize", 0)):
            problems.append(f"{REMOVE_DATA_ACTION} must run between InstallInitialize and InstallFinalize")
        if not (sequence.get("RemoveFiles", 0) < action_sequence):
            problems.append(f"{REMOVE_DATA_ACTION} must run after RemoveFiles")
        condition = conditions.get(REMOVE_DATA_ACTION, "")
        if not _is_uninstall_only_condition(condition):
            problems.append(
                f"{REMOVE_DATA_ACTION} condition must be {REMOVE_DATA_CONDITION!r} so only a full uninstall removes data"
            )

    setters = [
        candidate
        for candidate in custom_actions
        if int(candidate.get("Type") or 0) & CUSTOM_ACTION_BASIC_MASK == CUSTOM_ACTION_TYPE_PROPERTY
        and str(candidate.get("Source") or "") == REMOVE_DATA_ACTION
    ]
    if not setters:
        problems.append(
            f"{REMOVE_DATA_ACTION} has no immediate type 51 custom action setting its CustomActionData property"
        )
    else:
        setter = setters[0]
        setter_name = str(setter["Action"])
        setter_type = int(setter.get("Type") or 0)
        if setter_type & CUSTOM_ACTION_IN_SCRIPT:
            problems.append(f"{setter_name} must be an immediate custom action so it sets CustomActionData while the script is written")
        data = str(setter.get("Target") or "")
        if not data.startswith("base=[LocalAppDataFolder]Formularly;"):
            problems.append(
                f"{setter_name} CustomActionData must name [LocalAppDataFolder]Formularly, the Formularly folder under the user's local application data"
            )
        if ";ui=" not in data or "[UILevel]" not in data:
            problems.append(f"{setter_name} CustomActionData must include the UILevel property")
        if data != REMOVE_DATA_CUSTOM_ACTION_DATA:
            problems.append(
                f"{setter_name} CustomActionData must be {REMOVE_DATA_CUSTOM_ACTION_DATA!r}"
            )
        setter_sequence = sequence.get(setter_name)
        if setter_sequence is None:
            problems.append(f"{setter_name} is not in InstallExecuteSequence")
        else:
            if setter_name in ui_actions:
                problems.append(f"{setter_name} must not be in InstallUISequence")
            if action_sequence is not None and not (setter_sequence < action_sequence):
                problems.append(f"{setter_name} must run before {REMOVE_DATA_ACTION} in the execute sequence")
            if not (sequence.get("CostFinalize", 0) < setter_sequence):
                problems.append(f"{setter_name} must run after CostFinalize so [LocalAppDataFolder] is resolved")
            setter_condition = conditions.get(setter_name, "")
            if not _is_uninstall_only_condition(setter_condition):
                problems.append(
                    f"{setter_name} condition must be {REMOVE_DATA_CONDITION!r} so only a full uninstall sets its data"
                )

    if "FormularlyUninstall.js" in binary_keys:
        problems.append("the immediate uninstall script FormularlyUninstall.js must not be in the Binary table")
    for action_name, action_row in actions.items():
        if str(action_row.get("Source") or "") == "FormularlyUninstall.js":
            problems.append(f"custom action {action_name} still uses the immediate uninstall script FormularlyUninstall.js")
    return problems


def validate_close_running_action(
    tables: Dict[str, List[Dict[str, object]]],
    streams: Dict[str, bytes],
) -> List[str]:
    """Check the immediate action that closes a running Formularly.

    It must be the DLL entry point in the Binary table, immediate (no
    in-script, rollback or commit flag), never stop the installation
    (msidbCustomActionTypeContinue), and run in the execute sequence after
    CostFinalize (so INSTALLDIR is resolved) and FindRelatedProducts (so the
    older versions are known) and before InstallValidate and
    RemoveExistingProducts, for every kind of run (no condition).
    """
    problems: List[str] = []
    actions = {str(row["Action"]): row for row in (tables.get("CustomAction") or [])}
    sequence_rows = tables.get("InstallExecuteSequence") or []
    sequence = {str(row["Action"]): int(row["Sequence"] or 0) for row in sequence_rows}
    conditions = {str(row["Action"]): str(row.get("Condition") or "") for row in sequence_rows}
    ui_actions = {str(row["Action"]) for row in (tables.get("InstallUISequence") or [])}
    binary_keys = {str(row["Name"]) for row in (tables.get("Binary") or [])}

    row = actions.get(CLOSE_RUNNING_ACTION)
    if row is None:
        return [f"CustomAction table is missing {CLOSE_RUNNING_ACTION}"]
    action_type = int(row.get("Type") or 0)
    if action_type & CUSTOM_ACTION_BASIC_MASK != CUSTOM_ACTION_TYPE_DLL:
        problems.append(f"{CLOSE_RUNNING_ACTION} must be a DLL custom action from the Binary table (type 1)")
    if action_type & (CUSTOM_ACTION_RUN_MASK | CUSTOM_ACTION_NO_IMPERSONATE):
        problems.append(f"{CLOSE_RUNNING_ACTION} must be an immediate custom action")
    if not (action_type & CUSTOM_ACTION_CONTINUE):
        problems.append(f"{CLOSE_RUNNING_ACTION} must never stop the installation (msidbCustomActionTypeContinue 0x40)")
    source = str(row.get("Source") or "")
    if source != REMOVE_DATA_BINARY or source not in binary_keys:
        problems.append(f"{CLOSE_RUNNING_ACTION} must use the {REMOVE_DATA_BINARY} Binary row, not {source!r}")
    elif not streams.get(encode_stream_name("Binary." + source, False)):
        problems.append(f"{CLOSE_RUNNING_ACTION} has no Binary payload stream for {source!r}")
    if str(row.get("Target") or "") != CLOSE_RUNNING_ENTRY_POINT:
        problems.append(f"{CLOSE_RUNNING_ACTION} must call the DLL entry point {CLOSE_RUNNING_ENTRY_POINT}")

    position = sequence.get(CLOSE_RUNNING_ACTION)
    if position is None:
        problems.append(f"{CLOSE_RUNNING_ACTION} is not in InstallExecuteSequence")
        return problems
    if CLOSE_RUNNING_ACTION in ui_actions:
        problems.append(f"{CLOSE_RUNNING_ACTION} must not be in InstallUISequence")
    if conditions.get(CLOSE_RUNNING_ACTION):
        problems.append(f"{CLOSE_RUNNING_ACTION} must run for install, upgrade and uninstall alike (no condition)")
    for earlier in ("CostFinalize", "FindRelatedProducts"):
        if not (sequence.get(earlier, 0) < position):
            problems.append(f"{CLOSE_RUNNING_ACTION} must run after {earlier}")
    for later in ("InstallValidate", "RemoveExistingProducts", "InstallInitialize"):
        if later in sequence and not (position < sequence[later]):
            problems.append(f"{CLOSE_RUNNING_ACTION} must run before {later}")
    return problems


def validate_msi(data_or_path, expected_files: Optional[Dict[str, bytes]] = None) -> Dict[str, object]:
    """Validate an MSI produced by the generator and return a summary report."""
    package = read_msi(data_or_path)
    problems: List[str] = []
    tables = package.tables

    def require_table(name: str) -> List[Dict[str, object]]:
        rows = tables.get(name)
        if not rows:
            problems.append(f"missing or empty table {name}")
            return []
        return rows

    properties = {str(row["Property"]): row.get("Value") for row in require_table("Property")}
    for required in ("ProductCode", "UpgradeCode", "ProductName", "ProductVersion", "Manufacturer", "ProductLanguage", "ALLUSERS"):
        if required not in properties:
            problems.append(f"missing property {required}")
    if properties.get("ALLUSERS") != "1":
        problems.append("ALLUSERS must be 1 for a per-machine installation")
    for key in ("ProductCode", "UpgradeCode"):
        value = str(properties.get(key, ""))
        try:
            uuid.UUID(value.strip("{}"))
            if not (value.startswith("{") and value.endswith("}") and value == value.upper()):
                problems.append(f"{key} is not an upper-case brace-wrapped GUID: {value}")
        except ValueError:
            problems.append(f"{key} is not a GUID: {value}")

    file_rows = require_table("File")
    component_rows = require_table("Component")
    directory_rows = require_table("Directory")
    feature_rows = require_table("Feature")
    feature_components = require_table("FeatureComponents")
    registry_rows = require_table("Registry")
    shortcut_rows = require_table("Shortcut")
    media_rows = require_table("Media")
    sequence_rows = require_table("InstallExecuteSequence")
    custom_actions = require_table("CustomAction")
    upgrade_rows = require_table("Upgrade")
    launch_conditions = require_table("LaunchCondition")

    components = {str(row["Component"]): row for row in component_rows}
    file_keys = []
    sequences = []
    for row in file_rows:
        file_key = str(row["File"])
        file_keys.append(file_key)
        sequences.append(int(row["Sequence"] or 0))
        if str(row["Component_"]) not in components:
            problems.append(f"file {file_key} references unknown component {row['Component_']}")
        if int(row["FileSize"] or 0) < 0:
            problems.append(f"file {file_key} has a negative size")
    if sequences != sorted(sequences) or sequences != list(range(1, len(sequences) + 1)):
        problems.append("File.Sequence is not 1..N in File table order")
    for component_name, row in components.items():
        key_path = row.get("KeyPath")
        attributes = int(row["Attributes"] or 0)
        if attributes & 4:
            if not any(str(reg["Registry"]) == str(key_path) for reg in registry_rows):
                problems.append(f"component {component_name} registry key path is missing: {key_path}")
        else:
            if not any(str(f["File"]) == str(key_path) for f in file_rows):
                problems.append(f"component {component_name} file key path is missing: {key_path}")
        if str(row["Directory_"]) not in {str(d["Directory"]) for d in directory_rows}:
            problems.append(f"component {component_name} references unknown directory {row['Directory_']}")
    if feature_components:
        covered = {str(row["Component_"]) for row in feature_components}
        missing = set(components) - covered
        if missing:
            problems.append(f"components not linked to a feature: {sorted(missing)[:5]}")
    if not feature_rows:
        problems.append("Feature table is empty")
    for row in registry_rows:
        if str(row["Component_"]) not in components:
            problems.append(f"registry row {row['Registry']} references unknown component")
        value = str(row.get("Value") or "")
        if "formularly.exe" in value.lower() and "[installdir]" not in value.lower():
            problems.append(
                f"registry value {row['Registry']} hard-codes the install path instead of using [INSTALLDIR]: {value}"
            )

    # CAB contents must match the File table, in sequence order.
    if media_rows:
        media = media_rows[0]
        if int(media["LastSequence"] or 0) < max(sequences or [0]):
            problems.append("Media.LastSequence is smaller than the highest File.Sequence")
        cabinet = str(media.get("Cabinet") or "")
        if not cabinet.startswith("#"):
            problems.append("Media.Cabinet must name an embedded stream")
    if sorted(package.cab) != sorted(file_keys):
        missing = sorted(set(file_keys) - set(package.cab))
        extra = sorted(set(package.cab) - set(file_keys))
        if missing:
            problems.append(f"cabinet is missing files: {missing[:5]}")
        if extra:
            problems.append(f"cabinet has extra files: {extra[:5]}")
    # Cabinet entries are stored in File.Sequence order.
    if len(package.cab) == len(file_keys):
        cab_order = list(package.cab)  # insertion order from CFFILE table
        # parse_cab uses the CFFILE order, which must match the File table order.
        if cab_order != file_keys:
            problems.append("cabinet file order does not match File table order")
    if expected_files is not None:
        by_key = {str(row["File"]): row for row in file_rows}
        for file_key, expected in expected_files.items():
            if file_key not in package.cab:
                problems.append(f"expected payload missing from cabinet: {file_key}")
                continue
            if package.cab[file_key] != expected:
                problems.append(f"payload contents differ for {file_key}")
            if file_key in by_key and int(by_key[file_key]["FileSize"] or 0) != len(expected):
                problems.append(f"FileSize mismatch for {file_key}")

    # Shortcuts must point at a File key through the formatted target, and
    # their working directory must be the Directory row that follows INSTALLDIR.
    directory_ids = {str(d["Directory"]) for d in directory_rows}
    for row in shortcut_rows:
        target = str(row.get("Target") or "")
        if not target.startswith("[#") or not target.endswith("]"):
            problems.append(f"shortcut {row['Shortcut']} has an unsupported target: {target}")
        elif target[2:-1] not in file_keys:
            problems.append(f"shortcut {row['Shortcut']} targets unknown file {target}")
        if str(row["Component_"]) not in components:
            problems.append(f"shortcut {row['Shortcut']} references unknown component")
        if str(row["Directory_"]) not in directory_ids:
            problems.append(f"shortcut {row['Shortcut']} references unknown directory")
        working_dir = str(row.get("WkDir") or "")
        if working_dir != "INSTALLDIR":
            problems.append(f"shortcut {row['Shortcut']} working directory is not INSTALLDIR: {working_dir!r}")
        elif working_dir not in directory_ids:
            problems.append(f"shortcut {row['Shortcut']} references unknown working directory {working_dir}")

    # Custom action and sequence.
    action_by_name = {str(row["Action"]): row for row in custom_actions}
    action_sequences = {str(row["Action"]): int(row["Sequence"] or 0) for row in sequence_rows}
    for action_name in (
        "LaunchConditions",
        "FindRelatedProducts",
        "InstallValidate",
        "InstallInitialize",
        "RemoveExistingProducts",
        "InstallFiles",
        "WriteRegistryValues",
        "CreateShortcuts",
        "RemoveFiles",
        "InstallFinalize",
    ):
        if action_name not in action_sequences:
            problems.append(f"InstallExecuteSequence is missing standard action {action_name}")
    binary_keys = {str(row.get("Name")) for row in (tables.get("Binary") or [])}
    for row in custom_actions:
        basic_type = int(row["Type"] or 0) & CUSTOM_ACTION_BASIC_MASK
        if basic_type in (CUSTOM_ACTION_TYPE_DLL, CUSTOM_ACTION_TYPE_EXE, CUSTOM_ACTION_TYPE_JSCRIPT, 6):
            source = str(row.get("Source") or "")
            stream_name = encode_stream_name("Binary." + source, False)
            if source not in binary_keys or stream_name not in package.streams:
                label = "script custom action" if basic_type == CUSTOM_ACTION_TYPE_JSCRIPT else "Binary custom action"
                problems.append(f"{label} {row['Action']} has no Binary payload stream")
    problems.extend(validate_remove_data_action(tables, package.streams))
    problems.extend(validate_close_running_action(tables, package.streams))

    # Major-upgrade metadata: Upgrade table, FindRelatedProducts before
    # RemoveExistingProducts, and an early removal between InstallValidate and
    # InstallInitialize (one of the placements Windows Installer allows).
    secure_properties = {
        item.strip() for item in str(properties.get("SecureCustomProperties") or "").split(";") if item.strip()
    }
    if upgrade_rows:
        product_upgrade = str(properties.get("UpgradeCode") or "").upper()
        product_version = str(properties.get("ProductVersion") or "")
        version_parts = [part for part in product_version.split(".") if part != ""]
        three_field = ".".join(version_parts[:3])
        action_properties = set()
        for row in upgrade_rows:
            upgrade_code = str(row.get("UpgradeCode") or "").upper()
            if upgrade_code != product_upgrade:
                problems.append(f"Upgrade row UpgradeCode {upgrade_code} does not match the package UpgradeCode")
            action_property = str(row.get("ActionProperty") or "")
            if not action_property:
                problems.append("Upgrade row has no ActionProperty")
            elif action_property not in secure_properties:
                problems.append(f"Upgrade row ActionProperty {action_property} is not in SecureCustomProperties")
            action_properties.add(action_property)
            version_max = str(row.get("VersionMax") or "")
            if not version_max:
                problems.append("Upgrade row has no VersionMax")
            elif three_field and version_max != three_field:
                problems.append(f"Upgrade row VersionMax {version_max} does not match the three-field product version {three_field}")
            attributes = int(row.get("Attributes") or 0)
            if not (attributes & 512):
                problems.append("Upgrade row must include VersionMax inclusively for four-field product versions")
            if attributes & 2:
                problems.append("Upgrade row must not be OnlyDetect; older versions must be removed by RemoveExistingProducts")
            if row.get("VersionMin") is not None:
                problems.append("Upgrade row VersionMin must be null to detect all previous versions")
            if row.get("Remove") not in (None, ""):
                problems.append("Upgrade row Remove must be empty so the whole old product is removed")
        if not action_properties:
            problems.append("Upgrade table does not identify any products")
    if "FindRelatedProducts" in action_sequences and tables.get("InstallUISequence"):
        ui_actions = {str(row["Action"]) for row in tables.get("InstallUISequence", [])}
        if "FindRelatedProducts" not in ui_actions:
            # Measured on Windows 11: with the full interface the server skips
            # it as "already done on client side", so no older version is found.
            problems.append("FindRelatedProducts must also be in InstallUISequence")
    if "FindRelatedProducts" in action_sequences and "RemoveExistingProducts" in action_sequences:
        if not (action_sequences["FindRelatedProducts"] < action_sequences["RemoveExistingProducts"]):
            problems.append("FindRelatedProducts must run before RemoveExistingProducts")
        removal = action_sequences["RemoveExistingProducts"]
        install_validate = action_sequences["InstallValidate"]
        install_initialize = action_sequences["InstallInitialize"]
        install_finalize = action_sequences["InstallFinalize"]
        allowed = install_validate < removal < install_initialize or removal > install_finalize
        if not allowed:
            problems.append(
                "RemoveExistingProducts must be between InstallValidate and InstallInitialize or after InstallFinalize"
            )
    if "FormularlyCheckInstalledVersion" in action_by_name:
        sequence = action_sequences.get("FormularlyCheckInstalledVersion")
        if sequence is None or sequence >= action_sequences.get("LaunchConditions", 0):
            problems.append("FormularlyCheckInstalledVersion must run before LaunchConditions")
        ui_sequences = {str(row["Action"]): int(row["Sequence"] or 0) for row in tables.get("InstallUISequence", [])}
        if "FormularlyCheckInstalledVersion" in ui_sequences:
            if ui_sequences["FormularlyCheckInstalledVersion"] >= ui_sequences.get("LaunchConditions", 0):
                problems.append("FormularlyCheckInstalledVersion must run before LaunchConditions in the UI sequence")
        for prop in (
            "FORMULARLY_BLOCK_SAME",
            "FORMULARLY_BLOCK_NEWER",
            "FORMULARLY_INSTALLED_VERSION",
        ):
            if prop not in properties:
                problems.append(f"missing property {prop}")
            elif prop not in secure_properties:
                problems.append(f"property {prop} is not in SecureCustomProperties")
        conditions = " ".join(str(row.get("Condition") or "") for row in launch_conditions)
        descriptions = " ".join(str(row.get("Description") or "") for row in launch_conditions).lower()
        if "FORMULARLY_BLOCK_SAME" not in conditions or "FORMULARLY_BLOCK_NEWER" not in conditions:
            problems.append("LaunchCondition table lacks the same/older-version and newer-version conditions")
        if "already installed" not in descriptions or "newer version" not in descriptions:
            problems.append("LaunchCondition table lacks plain-worded same/newer version messages")

    # Summary information checks.
    summary = package.summary
    if not str(summary.get("template", "")).startswith(("x64;", "arm64;")):
        problems.append(f"unexpected summary template {summary.get('template')!r}")
    if summary.get("revision") != properties.get("ProductCode") and summary.get("revision") is None:
        problems.append("summary revision number is missing")
    if summary.get("page_count") is None:
        problems.append("summary page count is missing")
    if summary.get("word_count") is None:
        problems.append("summary word count is missing")

    report = {
        "ok": not problems,
        "problems": problems,
        "product_code": properties.get("ProductCode"),
        "upgrade_code": properties.get("UpgradeCode"),
        "product_version": properties.get("ProductVersion"),
        "product_name": properties.get("ProductName"),
        "summary": summary,
        "files": len(file_rows),
        "components": len(component_rows),
        "directories": len(directory_rows),
        "registry_values": len(registry_rows),
        "upgrade_rows": len(upgrade_rows),
        "shortcuts": len(shortcut_rows),
        "cab_files": len(package.cab),
        "streams": len(package.streams),
        "tables": sorted(package.tables),
    }
    return report
