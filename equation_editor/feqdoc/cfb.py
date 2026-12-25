"""Compound File Binary (OLE storage) reader and writer for embedded objects.

Word and PowerPoint store an embedded object as a compound file inside the
package (``word/embeddings/*.bin``).  A Formularly equation object keeps its
JSON payload in the ``Equation`` stream beside the usual ``\\x01CompObj``,
``\\x01Ole`` and ``\\x03ObjInfo`` streams.

The reader handles version 3 and 4 files including the mini stream, so it can
inspect files written by other producers.  The writer emits a compact version
3 file; stream data is padded to the mini-stream cutoff so every stream lives
in the regular FAT and any OLE reader can open it.
"""
from __future__ import annotations

import json
import re
import struct
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
FREESECT = 0xFFFFFFFF
ENDOFCHAIN = 0xFFFFFFFE
FATSECT = 0xFFFFFFFD
DIFATSECT = 0xFFFFFFFC
NOSTREAM = 0xFFFFFFFF
MINI_CUTOFF = 4096
MINI_SECTOR = 64

# Formularly Equation class id: {14209B92-0A1B-571E-AF61-84383679BB38}
FORMULARLY_CLSID = bytes.fromhex("929b20141b0a1e57af6184383679bb38")
FORMULARLY_CLSID_TEXT = "{14209B92-0A1B-571E-AF61-84383679BB38}"


class CfbError(ValueError):
    pass


def _u32(data: bytes, off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


def _u16(data: bytes, off: int) -> int:
    return struct.unpack_from("<H", data, off)[0]


@dataclass
class DirEntry:
    index: int
    name: str
    kind: int
    color: int
    left: int
    right: int
    child: int
    clsid: bytes
    start: int
    size: int


@dataclass
class CfbFile:
    streams: Dict[str, bytes] = field(default_factory=dict)
    entries: List[DirEntry] = field(default_factory=list)
    root_clsid: bytes = b"\x00" * 16
    major_version: int = 3

    def stream(self, name: str) -> Optional[bytes]:
        return self.streams.get(name)

    def clsid_of(self, name: str) -> Optional[bytes]:
        for e in self.entries:
            if e.name == name:
                return e.clsid
        return None


def _read_chain(fat: List[int], start: int, limit: int = 1_000_000) -> List[int]:
    out: List[int] = []
    seen = set()
    cur = start
    while cur not in (ENDOFCHAIN, FREESECT) and cur < len(fat):
        if cur in seen or len(out) > limit:
            raise CfbError("cyclic or oversized sector chain")
        seen.add(cur)
        out.append(cur)
        cur = fat[cur]
    return out


def read_cfb(data: bytes) -> CfbFile:
    if len(data) < 512 or not data.startswith(SIGNATURE):
        raise CfbError("not a compound file")
    major = _u16(data, 26)
    sector_shift = _u16(data, 30)
    mini_shift = _u16(data, 32)
    sector_size = 1 << sector_shift
    mini_size = 1 << mini_shift
    header_size = sector_size if major >= 4 else 512
    num_fat = _u32(data, 44)
    first_dir = _u32(data, 48)
    cutoff = _u32(data, 56) or MINI_CUTOFF
    first_minifat = _u32(data, 60)
    num_minifat = _u32(data, 64)
    first_difat = _u32(data, 68)
    num_difat = _u32(data, 72)

    def sector(sid: int) -> bytes:
        if sid in (ENDOFCHAIN, FREESECT, FATSECT, DIFATSECT):
            return b""
        off = header_size + sid * sector_size
        if off < 0 or off >= len(data):
            return b""
        return data[off:off + sector_size]

    # DIFAT -> list of FAT sector ids
    fat_sectors: List[int] = []
    for i in range(109):
        v = _u32(data, 76 + i * 4)
        if v not in (FREESECT, ENDOFCHAIN):
            fat_sectors.append(v)
    cur = first_difat
    per = sector_size // 4 - 1
    for _ in range(num_difat):
        if cur in (ENDOFCHAIN, FREESECT):
            break
        buf = sector(cur)
        if len(buf) < sector_size:
            break
        for i in range(per):
            v = _u32(buf, i * 4)
            if v not in (FREESECT, ENDOFCHAIN):
                fat_sectors.append(v)
        cur = _u32(buf, per * 4)
    fat_sectors = fat_sectors[:max(num_fat, len(fat_sectors))]
    fat: List[int] = []
    for sid in fat_sectors:
        buf = sector(sid)
        if len(buf) < sector_size:
            continue
        fat.extend(struct.unpack("<%dI" % (sector_size // 4), buf))

    # directory entries
    dir_bytes = b"".join(sector(s) for s in _read_chain(fat, first_dir))
    entries: List[DirEntry] = []
    for i in range(0, len(dir_bytes), 128):
        raw = dir_bytes[i:i + 128]
        if len(raw) < 128:
            break
        name_len = _u16(raw, 64)
        if name_len < 2 or name_len > 64:
            name = ""
        else:
            name = raw[:name_len - 2].decode("utf-16-le", errors="replace")
        kind = raw[66]
        if kind == 0:
            entries.append(DirEntry(i // 128, "", 0, 0, NOSTREAM, NOSTREAM, NOSTREAM,
                                    raw[80:96], 0, 0))
            continue
        clsid = raw[80:96]
        start = _u32(raw, 116)
        size = struct.unpack_from("<Q", raw, 120)[0]
        if major == 3:
            size &= 0xFFFFFFFF
        entries.append(DirEntry(i // 128, name, kind, raw[67], _u32(raw, 68),
                                _u32(raw, 72), _u32(raw, 76), clsid, start, size))

    root = next((e for e in entries if e.kind == 5), None)
    mini_stream = b""
    mini_fat: List[int] = []
    if root is not None and root.size > 0:
        mini_stream = b"".join(sector(s) for s in _read_chain(fat, root.start))[:root.size]
    if first_minifat not in (ENDOFCHAIN, FREESECT) and num_minifat:
        mf_bytes = b"".join(sector(s) for s in _read_chain(fat, first_minifat))
        mini_fat = list(struct.unpack("<%dI" % (len(mf_bytes) // 4), mf_bytes[:len(mf_bytes) // 4 * 4]))

    def read_stream(entry: DirEntry) -> bytes:
        if entry.size <= 0:
            return b""
        if entry.size < cutoff and mini_stream:
            chain = _read_chain(mini_fat, entry.start)
            out = b"".join(mini_stream[s * mini_size:(s + 1) * mini_size] for s in chain)
            return out[:entry.size]
        chain = _read_chain(fat, entry.start)
        out = b"".join(sector(s) for s in chain)
        return out[:entry.size]

    streams: Dict[str, bytes] = {}

    # flatten the red-black tree rooted at the root entry's child
    def walk(idx: int, prefix: str) -> None:
        if idx in (NOSTREAM, 0xFFFFFFFF) or idx >= len(entries):
            return
        e = entries[idx]
        if e.kind == 0:
            return
        walk(e.left, prefix)
        path = f"{prefix}{e.name}"
        if e.kind == 2:
            streams[path] = read_stream(e)
        elif e.kind == 1:
            walk(e.child, path + "/")
        walk(e.right, prefix)

    if root is not None:
        walk(root.child, "")
        for e in entries:
            if e.kind == 2 and e.name not in streams:
                # orphaned stream entry: expose it by bare name
                streams.setdefault(e.name, read_stream(e))
    return CfbFile(streams=streams, entries=entries,
                   root_clsid=root.clsid if root is not None else b"\x00" * 16,
                   major_version=major)


# --- writing ----------------------------------------------------------------
def _cfb_sort_key(name: str) -> Tuple[int, str]:
    return (len(name), name.upper())


def build_cfb(streams: Dict[str, bytes], *, root_clsid: bytes = b"\x00" * 16,
              sector_size: int = 512) -> bytes:
    """Build a version 3 compound file holding ``streams`` at the root.

    Streams smaller than the mini-stream cutoff live in the mini stream with
    their exact declared size; larger streams use regular sectors.  Both
    layouts are read back by :func:`read_cfb` and by OLE readers.
    """
    if sector_size != 512:
        raise CfbError("only 512-byte sectors are written")
    items = [(name, bytes(data)) for name, data in streams.items() if name]
    for name, _ in items:
        if len(name.encode("utf-16-le")) > 62:
            raise CfbError(f"stream name too long: {name!r}")
    mini_size = 64
    small = [(n, d) for n, d in items if 0 < len(d) < MINI_CUTOFF]
    large = [(n, d) for n, d in items if len(d) >= MINI_CUTOFF]
    empty = [n for n, d in items if not d]

    # mini stream + mini FAT
    mini_fat: List[int] = []
    mini_data = bytearray()
    mini_start: Dict[str, int] = {}
    for name, data in small:
        count = (len(data) + mini_size - 1) // mini_size
        start = len(mini_fat)
        mini_start[name] = start
        for i in range(count):
            mini_fat.append(start + i + 1 if i + 1 < count else ENDOFCHAIN)
        mini_data += data + b"\x00" * (count * mini_size - len(data))
    mini_sectors = (len(mini_data) + sector_size - 1) // sector_size if mini_data else 0
    minifat_sectors = (len(mini_fat) * 4 + sector_size - 1) // sector_size if mini_fat else 0

    large_sectors = {name: (len(data) + sector_size - 1) // sector_size for name, data in large}
    data_sector_count = sum(large_sectors.values()) + mini_sectors
    dir_sectors = (128 * (1 + len(items)) + sector_size - 1) // sector_size
    fat_sectors = 1
    while True:
        total = data_sector_count + minifat_sectors + dir_sectors + fat_sectors
        needed = (total * 4 + sector_size - 1) // sector_size
        if needed == fat_sectors:
            break
        fat_sectors = needed
    if fat_sectors > 109:
        raise CfbError("compound file too large for header DIFAT")
    total_sectors = data_sector_count + minifat_sectors + dir_sectors + fat_sectors
    fat = [FREESECT] * (fat_sectors * (sector_size // 4))

    def allocate_chain(count: int, start: int) -> None:
        for i in range(count):
            sid = start + i
            fat[sid] = sid + 1 if i + 1 < count else ENDOFCHAIN

    next_sector = 0
    large_start: Dict[str, int] = {}
    for name, data in large:
        count = large_sectors[name]
        large_start[name] = next_sector
        allocate_chain(count, next_sector)
        next_sector += count
    mini_stream_start = next_sector if mini_sectors else ENDOFCHAIN
    if mini_sectors:
        allocate_chain(mini_sectors, next_sector)
        next_sector += mini_sectors
    minifat_start = next_sector if minifat_sectors else ENDOFCHAIN
    if minifat_sectors:
        allocate_chain(minifat_sectors, next_sector)
        next_sector += minifat_sectors
    dir_start = next_sector
    allocate_chain(dir_sectors, dir_start)
    next_sector += dir_sectors
    fat_start = next_sector
    for i in range(fat_sectors):
        fat[fat_start + i] = FATSECT

    def make_entry(name: str, kind: int, start: Optional[int], size: int,
                   clsid: bytes, left: int = NOSTREAM, right: int = NOSTREAM,
                   child: int = NOSTREAM) -> bytearray:
        raw = bytearray(128)
        enc = name.encode("utf-16-le") + b"\x00\x00"
        raw[:len(enc)] = enc
        struct.pack_into("<H", raw, 64, len(enc))
        raw[66] = kind
        raw[67] = 1  # black
        struct.pack_into("<III", raw, 68, left, right, child)
        raw[80:96] = clsid[:16].ljust(16, b"\x00")
        struct.pack_into("<I", raw, 116, start if start is not None else ENDOFCHAIN)
        struct.pack_into("<Q", raw, 120, size)
        return raw

    names = [name for name, _ in items]
    order = sorted(range(len(items)), key=lambda i: _cfb_sort_key(names[i]))
    entries: List[bytearray] = [bytearray(128) for _ in range(1 + len(items))]

    def entry_for(name: str) -> bytearray:
        data = dict(items)[name]
        if not data:
            return make_entry(name, 2, ENDOFCHAIN, 0, b"\x00" * 16)
        if len(data) < MINI_CUTOFF:
            return make_entry(name, 2, mini_start[name], len(data), b"\x00" * 16)
        return make_entry(name, 2, large_start[name], len(data), b"\x00" * 16)

    def fill(lo: int, hi: int, index_of: Dict[int, int]) -> int:
        if lo > hi:
            return NOSTREAM
        mid = (lo + hi) // 2
        original = order[mid]
        idx = index_of[original]
        name = names[original]
        left_idx = index_of[order[(lo + mid - 1) // 2]] if lo <= mid - 1 else NOSTREAM
        right_idx = index_of[order[(mid + 1 + hi) // 2]] if mid + 1 <= hi else NOSTREAM
        entries[idx] = make_entry(name, 2, None, 0, b"\x00" * 16,
                                  left=left_idx, right=right_idx)
        data = dict(items)[name]
        if data:
            start = mini_start[name] if len(data) < MINI_CUTOFF else large_start[name]
            entries[idx] = make_entry(name, 2, start, len(data), b"\x00" * 16,
                                      left=left_idx, right=right_idx)
        fill(lo, mid - 1, index_of)
        fill(mid + 1, hi, index_of)
        return idx

    index_of = {orig: j + 1 for j, orig in enumerate(order)}
    root_child = NOSTREAM
    if order:
        root_child = fill(0, len(order) - 1, index_of)
    entries[0] = make_entry("Root Entry", 5, mini_stream_start,
                            len(mini_data), root_clsid, child=root_child)

    header = bytearray(512)
    header[0:8] = SIGNATURE
    struct.pack_into("<H", header, 24, 0x003E)
    struct.pack_into("<H", header, 26, 0x0003)
    struct.pack_into("<H", header, 28, 0xFFFE)
    struct.pack_into("<H", header, 30, 9)
    struct.pack_into("<H", header, 32, 6)
    struct.pack_into("<I", header, 40, 0)
    struct.pack_into("<I", header, 44, fat_sectors)
    struct.pack_into("<I", header, 48, dir_start)
    struct.pack_into("<I", header, 52, 0)
    struct.pack_into("<I", header, 56, MINI_CUTOFF)
    struct.pack_into("<I", header, 60, minifat_start)
    struct.pack_into("<I", header, 64, minifat_sectors)
    struct.pack_into("<I", header, 68, ENDOFCHAIN)
    struct.pack_into("<I", header, 72, 0)
    for i in range(109):
        struct.pack_into("<I", header, 76 + i * 4,
                         fat_start + i if i < fat_sectors else FREESECT)

    out = bytearray(header)
    for name, data in large:
        count = large_sectors[name]
        out += data + b"\x00" * (count * sector_size - len(data))
    if mini_sectors:
        out += bytes(mini_data) + b"\x00" * (mini_sectors * sector_size - len(mini_data))
    if minifat_sectors:
        mini_blob = struct.pack("<%dI" % len(mini_fat), *mini_fat)
        mini_blob += b"\x00" * (minifat_sectors * sector_size - len(mini_blob))
        out += mini_blob
    dir_blob = b"".join(bytes(e) for e in entries)
    dir_blob += b"\x00" * (dir_sectors * sector_size - len(dir_blob))
    out += dir_blob
    out += struct.pack("<%dI" % len(fat), *fat)
    return bytes(out)


# --- embedded object helpers ------------------------------------------------
def _lps(text: str) -> bytes:
    raw = text.encode("ascii", "replace") + b"\x00"
    return struct.pack("<I", len(raw)) + raw


def build_compobj(*, progid: str = "Formularly.Equation",
                  user_type: str = "Formularly Equation",
                  clipboard_format: str = "Formularly Equation Data") -> bytes:
    """MS-OLEDS CompObj stream naming the Formularly object class.

    Layout: version/byte-order/OS header with the class id, then the ANSI
    user type, clipboard format and ProgID, a marker and three empty UTF-16
    strings (the same shape Office writes for embedded objects).
    """
    out = bytearray()
    out += struct.pack("<III", 0x00000001, 0xFFFE, 0x00000A03)
    out += FORMULARLY_CLSID
    out += _lps(user_type) + _lps(clipboard_format) + _lps(progid)
    out += struct.pack("<I", 0x71B239F4)
    out += struct.pack("<III", 0, 0, 0)
    return bytes(out)


def parse_compobj(data: bytes) -> Dict[str, str]:
    """Extract the user type, clipboard format and ProgID from a CompObj stream."""
    vals: List[str] = []
    if len(data) >= 32:
        pos = 28
        for _ in range(3):
            if pos + 4 > len(data):
                break
            n = struct.unpack_from("<I", data, pos)[0]
            pos += 4
            if n == 0 or n > len(data) - pos:
                break
            raw = data[pos:pos + n]
            pos += n
            vals.append(raw.split(b"\x00", 1)[0].decode("ascii", "replace"))
    if len(vals) < 3:
        vals = [m.group(0).decode("ascii", "replace")
                for m in re.finditer(rb"[\x20-\x7e]{3,}", data)]
        progid = ""
        for s in vals:
            low = s.lower()
            if low in ("formularly.equation", "formularly.equation.1",
                       "formularly.equation.2") or low.startswith("equation."):
                progid = s
        return {"progid": progid, "strings": vals,
                "user_type": vals[0] if vals else "",
                "clipboard_format": vals[1] if len(vals) > 1 else ""}
    user_type, clipboard_format, progid = vals[0], vals[1], vals[2]
    return {"progid": progid, "user_type": user_type,
            "clipboard_format": clipboard_format,
            "strings": [v for v in vals if v]}


def build_equation_ole(payload_json: str, *, progid: str = "Formularly.Equation",
                       user_type: str = "Formularly Equation") -> bytes:
    """Build the embedded compound file for one equation object."""
    streams = {
        "\x01CompObj": build_compobj(progid=progid, user_type=user_type),
        "\x01Ole": struct.pack("<IIIII", 0x02000001, 0x00000008, 0, 0, 0),
        "\x03ObjInfo": bytes.fromhex("000003000400"),
        "Formularly Equation": payload_json.encode("utf-8"),
    }
    return build_cfb(streams, root_clsid=FORMULARLY_CLSID)


def extract_equation_json(data: bytes) -> Optional[str]:
    """Return the JSON payload text stored in an embedded equation object."""
    try:
        cfb = read_cfb(data)
    except CfbError:
        return None
    candidates: List[bytes] = []
    known = ("Formularly Equation", "Equation", "FormularlyEquation", "Equation Native")
    for name in known:
        if name in cfb.streams:
            candidates.append(cfb.streams[name])
    candidates.extend(v for k, v in cfb.streams.items() if k not in known)
    for raw in candidates:
        text = raw.decode("utf-8", errors="ignore").strip("\x00 \t\r\n")
        if not text.startswith("{"):
            idx = text.find("{")
            if idx < 0:
                continue
            text = text[idx:]
        try:
            obj = json.loads(text)
        except Exception:  # noqa: BLE001
            # trailing padding after JSON
            end = text.rfind("}")
            if end > 0:
                try:
                    obj = json.loads(text[:end + 1])
                except Exception:  # noqa: BLE001
                    continue
            else:
                continue
        if isinstance(obj, dict) and ("id" in obj or "ast" in obj or "latex" in obj):
            return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return None
