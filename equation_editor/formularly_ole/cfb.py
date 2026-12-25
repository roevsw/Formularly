"""Compound File Binary (OLE compound file) reader and writer.

A pure standard-library implementation of the container format used for
embedded OLE objects in Word and PowerPoint packages.  It supports both
version 3 (512-byte sectors) and version 4 (4096-byte sectors) files,
the mini stream and mini FAT, DIFAT chains for files with more than 109
FAT sectors, nested storages, and the directory red-black tree.

The public surface is small:

    read_cfb(data) -> CompoundFile
    write_cfb(tree, version=3, root_clsid=None) -> bytes
    is_cfb(data) -> bool

``tree`` is either a :class:`Storage` or a mapping whose values are bytes
(streams) or further mappings/``Storage`` objects (sub-storages).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple, Union

CFB_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

# Special sector numbers (MS-CFB 2.1).
MAXREGSECT = 0xFFFFFFFA
DIFSECT = 0xFFFFFFFC
FATSECT = 0xFFFFFFFD
ENDOFCHAIN = 0xFFFFFFFE
FREESECT = 0xFFFFFFFF
NOSTREAM = 0xFFFFFFFF

HEADER_SIZE = 512
MINI_SECTOR_SIZE = 64
MINI_STREAM_CUTOFF = 4096
V3_SECTOR_SIZE = 512
V4_SECTOR_SIZE = 4096

OBJ_STORAGE = 1
OBJ_STREAM = 2
OBJ_ROOT = 5

COLOR_RED = 0
COLOR_BLACK = 1

_NAME_MAX_UNITS = 31
_NAME_FORBIDDEN = frozenset("/\\:!")
_MAX_V3_STREAM_SIZE = 0x80000000


class CFBError(ValueError):
    """Raised when a compound file is malformed or cannot be written."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def is_cfb(data: bytes) -> bool:
    """Return True when ``data`` starts with the compound file signature."""
    return isinstance(data, (bytes, bytearray, memoryview)) and bytes(data[:8]) == CFB_SIGNATURE


def clsid_to_str(raw: bytes) -> str:
    """Format a 16-byte little-endian GUID as ``{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}``."""
    if len(raw) != 16:
        raise ValueError("a CLSID is 16 bytes")
    data1, data2, data3 = struct.unpack_from("<IHH", raw, 0)
    rest = raw[8:].hex().upper()
    return "{%08X-%04X-%04X-%s-%s}" % (data1, data2, data3, rest[:4], rest[4:])


def clsid_from_str(text: str) -> bytes:
    """Parse ``{XXXXXXXX-XXXX-XXXX-XXXX-XXXXXXXXXXXX}`` into its 16-byte little-endian form."""
    cleaned = text.strip().strip("{}").replace("-", "")
    if len(cleaned) != 32:
        raise ValueError("a CLSID string has 32 hexadecimal digits")
    try:
        raw = bytes.fromhex(cleaned)
    except ValueError as exc:
        raise ValueError("a CLSID string contains only hexadecimal digits") from exc
    data1, data2, data3 = struct.unpack_from(">IHH", raw, 0)
    return struct.pack("<IHH", data1, data2, data3) + raw[8:]


def cfb_name_key(name: str) -> Tuple[int, Tuple[int, ...]]:
    """Sort key used by the directory red-black tree (MS-CFB 2.6.4).

    Names compare first by length in UTF-16 code units and then by their
    upper-cased UTF-16 code units.  Characters whose upper-case form is not
    a single code unit compare as themselves.
    """
    raw = name.encode("utf-16-le")
    units = struct.unpack("<%dH" % (len(raw) // 2), raw)
    upper: List[int] = []
    for unit in units:
        char = chr(unit)
        up = char.upper()
        if len(up) == 1 and ord(up) < 0x10000:
            upper.append(ord(up))
        else:
            upper.append(unit)
    return (len(units), tuple(upper))


def validate_name(name: str) -> None:
    """Check a directory entry name against the compound file restrictions."""
    if not isinstance(name, str):
        raise CFBError("directory entry name must be a string")
    if not name:
        raise CFBError("directory entry name must not be empty")
    try:
        encoded = name.encode("utf-16-le")
    except UnicodeEncodeError as exc:
        raise CFBError("directory entry name is not valid UTF-16: %r" % (name,)) from exc
    if len(encoded) // 2 > _NAME_MAX_UNITS:
        raise CFBError("directory entry name exceeds %d UTF-16 code units: %r"
                       % (_NAME_MAX_UNITS, name))
    for char in name:
        if char == "\x00" or char in _NAME_FORBIDDEN:
            raise CFBError("directory entry name contains a forbidden character %r: %r"
                           % (char, name))


# ---------------------------------------------------------------------------
# Public tree and entry types
# ---------------------------------------------------------------------------

@dataclass
class DirEntry:
    """One parsed directory entry."""

    name: str = ""
    object_type: int = 0
    color: int = COLOR_BLACK
    left: int = NOSTREAM
    right: int = NOSTREAM
    child: int = NOSTREAM
    clsid: bytes = b"\x00" * 16
    state_bits: int = 0
    creation_time: int = 0
    modified_time: int = 0
    start_sector: int = ENDOFCHAIN
    stream_size: int = 0

    @property
    def is_storage(self) -> bool:
        return self.object_type in (OBJ_STORAGE, OBJ_ROOT)

    @property
    def is_stream(self) -> bool:
        return self.object_type == OBJ_STREAM


@dataclass
class Storage:
    """A storage node used when building a compound file."""

    name: str = "Root Entry"
    clsid: bytes = b"\x00" * 16
    state_bits: int = 0
    creation_time: int = 0
    modified_time: int = 0
    children: Dict[str, Any] = field(default_factory=dict)

    def add_stream(self, name: str, data: bytes) -> "Storage":
        self.children[name] = bytes(data)
        return self

    def add_storage(self, name: str, clsid: bytes = b"\x00" * 16,
                    state_bits: int = 0) -> "Storage":
        child = Storage(name=name, clsid=clsid, state_bits=state_bits)
        self.children[name] = child
        return child

    def __getitem__(self, name: str) -> Any:
        return self.children[name]

    def __contains__(self, name: str) -> bool:
        return name in self.children


def _as_clsid(value: Any) -> bytes:
    if value is None:
        return b"\x00" * 16
    if isinstance(value, str):
        return clsid_from_str(value)
    raw = bytes(value)
    if len(raw) != 16:
        raise CFBError("a CLSID must be 16 bytes")
    return raw


# ---------------------------------------------------------------------------
# Directory tree (red-black) construction and validation
# ---------------------------------------------------------------------------

class _BuildNode:
    """Mutable node used while laying out a compound file."""

    __slots__ = ("name", "is_storage", "data", "clsid", "state_bits",
                 "creation_time", "modified_time", "children", "index",
                 "object_type", "left", "right", "parent", "color",
                 "start_sector", "stream_size", "key")

    def __init__(self, name: str, is_storage: bool):
        self.name = name
        self.is_storage = is_storage
        self.data = b""
        self.clsid = b"\x00" * 16
        self.state_bits = 0
        self.creation_time = 0
        self.modified_time = 0
        self.children: List["_BuildNode"] = []
        self.index = -1
        self.object_type = OBJ_STORAGE if is_storage else OBJ_STREAM
        # Red-black tree links over siblings (None stands for NOSTREAM).
        self.left: Optional["_BuildNode"] = None
        self.right: Optional["_BuildNode"] = None
        self.parent: Optional["_BuildNode"] = None
        self.color = COLOR_RED
        self.start_sector = ENDOFCHAIN
        self.stream_size = 0
        self.key: Tuple[int, Tuple[int, ...]] = (0, ())


def _normalise_tree(tree: Union[Storage, Mapping[str, Any]], root_clsid: Optional[Any],
                    root_name: str) -> _BuildNode:
    def convert(name: str, value: Any) -> _BuildNode:
        validate_name(name)
        if isinstance(value, Storage):
            node = _BuildNode(name, True)
            node.clsid = _as_clsid(value.clsid)
            node.state_bits = int(value.state_bits)
            node.creation_time = int(value.creation_time)
            node.modified_time = int(value.modified_time)
            node.children = _convert_children(name, value.children)
            return node
        if isinstance(value, Mapping):
            node = _BuildNode(name, True)
            node.children = _convert_children(name, value)
            return node
        if isinstance(value, (bytes, bytearray, memoryview)):
            node = _BuildNode(name, False)
            node.data = bytes(value)
            return node
        raise CFBError("unsupported value for %r: expected bytes or a storage mapping" % (name,))

    def _convert_children(parent_name: str, mapping: Mapping[str, Any]) -> List[_BuildNode]:
        seen: Dict[Tuple[int, Tuple[int, ...]], str] = {}
        nodes: List[_BuildNode] = []
        for child_name, child_value in mapping.items():
            node = convert(child_name, child_value)
            key = cfb_name_key(child_name)
            if key in seen:
                raise CFBError("duplicate entry name in %r: %r and %r"
                               % (parent_name, seen[key], child_name))
            seen[key] = child_name
            nodes.append(node)
        nodes.sort(key=lambda n: cfb_name_key(n.name))
        for node in nodes:
            node.key = cfb_name_key(node.name)
        return nodes

    if isinstance(tree, Storage):
        root = _BuildNode(root_name if tree.name in ("", "Root Entry") else tree.name, True)
        root.clsid = _as_clsid(root_clsid if root_clsid is not None else tree.clsid)
        root.state_bits = int(tree.state_bits)
        root.creation_time = int(tree.creation_time)
        root.modified_time = int(tree.modified_time)
        root.children = _convert_children(root.name, tree.children)
    elif isinstance(tree, Mapping):
        root = _BuildNode(root_name, True)
        root.clsid = _as_clsid(root_clsid)
        root.children = _convert_children(root.name, tree)
    else:
        raise CFBError("compound file root must be a Storage or a mapping")
    return root


def _rb_rotate_left(root: _BuildNode, x: _BuildNode) -> _BuildNode:
    y = x.right
    assert y is not None
    x.right = y.left
    if y.left is not None:
        y.left.parent = x
    y.parent = x.parent
    if x.parent is None:
        root = y
    elif x is x.parent.left:
        x.parent.left = y
    else:
        x.parent.right = y
    y.left = x
    x.parent = y
    return root


def _rb_rotate_right(root: _BuildNode, x: _BuildNode) -> _BuildNode:
    y = x.left
    assert y is not None
    x.left = y.right
    if y.right is not None:
        y.right.parent = x
    y.parent = x.parent
    if x.parent is None:
        root = y
    elif x is x.parent.right:
        x.parent.right = y
    else:
        x.parent.left = y
    y.right = x
    x.parent = y
    return root


def _rb_insert(root: Optional[_BuildNode], node: _BuildNode) -> _BuildNode:
    node.left = node.right = node.parent = None
    node.color = COLOR_RED
    parent: Optional[_BuildNode] = None
    current = root
    while current is not None:
        parent = current
        if node.key < current.key:
            current = current.left
        else:
            current = current.right
    node.parent = parent
    if parent is None:
        root = node
    elif node.key < parent.key:
        parent.left = node
    else:
        parent.right = node
    return _rb_insert_fixup(root, node)


def _rb_insert_fixup(root: _BuildNode, z: _BuildNode) -> _BuildNode:
    while z.parent is not None and z.parent.color == COLOR_RED:
        parent = z.parent
        grand = parent.parent
        if grand is None:
            break
        if parent is grand.left:
            uncle = grand.right
            if uncle is not None and uncle.color == COLOR_RED:
                parent.color = COLOR_BLACK
                uncle.color = COLOR_BLACK
                grand.color = COLOR_RED
                z = grand
            else:
                if z is parent.right:
                    z = parent
                    root = _rb_rotate_left(root, z)
                    parent = z.parent
                    grand = parent.parent if parent is not None else None
                    if grand is None:
                        break
                parent.color = COLOR_BLACK
                grand.color = COLOR_RED
                root = _rb_rotate_right(root, grand)
        else:
            uncle = grand.left
            if uncle is not None and uncle.color == COLOR_RED:
                parent.color = COLOR_BLACK
                uncle.color = COLOR_BLACK
                grand.color = COLOR_RED
                z = grand
            else:
                if z is parent.left:
                    z = parent
                    root = _rb_rotate_right(root, z)
                    parent = z.parent
                    grand = parent.parent if parent is not None else None
                    if grand is None:
                        break
                parent.color = COLOR_BLACK
                grand.color = COLOR_RED
                root = _rb_rotate_left(root, grand)
    root.color = COLOR_BLACK
    return root


def _build_sibling_tree(nodes: List[_BuildNode]) -> Optional[_BuildNode]:
    """Insert sorted sibling nodes into a red-black tree and return its root."""
    root: Optional[_BuildNode] = None
    for node in sorted(nodes, key=lambda n: n.key):
        root = _rb_insert(root, node)
    return root


def _validate_rb_tree(entries: Sequence[Optional[DirEntry]], root_index: int,
                      prefix: str, strict: bool = False) -> Tuple[List[str], List[str]]:
    """Validate ordering and red-black balance of one sibling tree.

    Returns ``(errors, warnings)``.  Ordering, cycles and red/red links are
    always errors; black-height balance and the colour of the tree root are
    strict errors when ``strict`` is true and warnings otherwise, because
    some Office writers emit trees that are ordered but not perfectly
    balanced.
    """
    errors: List[str] = []
    warnings: List[str] = []
    soft = errors if strict else warnings
    if root_index == NOSTREAM:
        return errors, warnings
    if root_index >= len(entries) or entries[root_index] is None:
        return ["%s: child index %d is out of range" % (prefix, root_index)], warnings

    # In-order traversal: checks BST order and collects nodes.
    order: List[int] = []
    stack: List[int] = []
    current = root_index
    seen = set()
    while stack or current != NOSTREAM:
        while current != NOSTREAM:
            if current in seen:
                return ["%s: directory tree contains a cycle at index %d" % (prefix, current)], warnings
            seen.add(current)
            if current >= len(entries) or entries[current] is None:
                return ["%s: directory tree references missing entry %d" % (prefix, current)], warnings
            stack.append(current)
            current = entries[current].left
        current = stack.pop()
        order.append(current)
        current = entries[current].right

    for left_idx, right_idx in zip(order, order[1:]):
        left_entry = entries[left_idx]
        right_entry = entries[right_idx]
        assert left_entry is not None and right_entry is not None
        if not cfb_name_key(left_entry.name) < cfb_name_key(right_entry.name):
            errors.append("%s: directory order is invalid: %r before %r"
                          % (prefix, left_entry.name, right_entry.name))
            break

    # Post-order traversal: check red/red and black-height balance.
    heights: Dict[int, int] = {}
    post: List[Tuple[int, bool]] = [(root_index, False)]
    while post:
        idx, expanded = post.pop()
        entry = entries[idx]
        assert entry is not None
        if not expanded:
            post.append((idx, True))
            if entry.right != NOSTREAM:
                post.append((entry.right, False))
            if entry.left != NOSTREAM:
                post.append((entry.left, False))
            continue
        left = entries[entry.left] if entry.left != NOSTREAM and entry.left < len(entries) else None
        right = entries[entry.right] if entry.right != NOSTREAM and entry.right < len(entries) else None
        if entry.color == COLOR_RED:
            if (left is not None and left.color == COLOR_RED) or \
                    (right is not None and right.color == COLOR_RED):
                errors.append("%s: red directory entry %r has a red child" % (prefix, entry.name))
        left_h = 1 if entry.left == NOSTREAM else heights.get(entry.left, 0)
        right_h = 1 if entry.right == NOSTREAM else heights.get(entry.right, 0)
        if left_h != right_h:
            soft.append("%s: directory tree is unbalanced at %r (%d vs %d black nodes)"
                        % (prefix, entry.name, left_h, right_h))
            break
        heights[idx] = left_h + (1 if entry.color == COLOR_BLACK else 0)

    root_entry = entries[root_index]
    assert root_entry is not None
    if root_entry.color != COLOR_BLACK:
        soft.append("%s: directory tree root %r is not black" % (prefix, root_entry.name))
    return errors, warnings


# ---------------------------------------------------------------------------
# Reader
# ---------------------------------------------------------------------------

class CompoundFile:
    """Read access to a compound file held in memory."""

    def __init__(self, data: bytes):
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise CFBError("compound file data must be bytes")
        self.data = bytes(data)
        self.major_version = 0
        self.minor_version = 0
        self.sector_size = V3_SECTOR_SIZE
        self.mini_sector_size = MINI_SECTOR_SIZE
        self.mini_cutoff = MINI_STREAM_CUTOFF
        self.root_clsid = b"\x00" * 16
        self.entries: List[Optional[DirEntry]] = []
        self._paths: Dict[str, DirEntry] = {}
        self._index_paths: Dict[int, str] = {}
        self._children: Dict[int, List[int]] = {}
        self._mini_stream = b""
        self._mini_fat: List[int] = []
        self._parse()

    # -- parsing ------------------------------------------------------------
    def _parse(self) -> None:
        data = self.data
        if len(data) < HEADER_SIZE:
            raise CFBError("compound file is shorter than its 512-byte header")
        if data[:8] != CFB_SIGNATURE:
            raise CFBError("not a compound file: bad signature")
        (minor, major, byte_order, sector_shift, mini_shift) = struct.unpack_from("<HHHHH", data, 0x18)
        if byte_order != 0xFFFE:
            raise CFBError("unsupported byte order 0x%04X" % byte_order)
        if major not in (3, 4):
            raise CFBError("unsupported compound file version %d" % major)
        if minor != 0x003E:
            raise CFBError("unsupported minor version 0x%04X" % minor)
        expected_shift = 9 if major == 3 else 12
        if sector_shift != expected_shift:
            raise CFBError("sector shift %d does not match version %d" % (sector_shift, major))
        if mini_shift != 6:
            raise CFBError("unsupported mini sector shift %d" % mini_shift)
        self.minor_version = minor
        self.major_version = major
        self.sector_size = 1 << sector_shift
        self.mini_sector_size = 1 << mini_shift

        (num_dir_sectors, num_fat, first_dir, _tx, cutoff, first_mfat, num_mfat,
         first_difat, num_difat) = struct.unpack_from("<IIIIIIIII", data, 0x28)
        if cutoff != MINI_STREAM_CUTOFF:
            # Some writers store a different value; the format requires 4096.
            if cutoff < MINI_SECTOR_SIZE or cutoff > 1 << 20:
                raise CFBError("invalid mini stream cutoff %d" % cutoff)
        self.mini_cutoff = cutoff
        self._num_dir_sectors = num_dir_sectors
        self._num_fat = num_fat

        if len(data) % self.sector_size:
            raise CFBError("compound file length %d is not a multiple of the sector size %d"
                           % (len(data), self.sector_size))
        self._num_sectors = len(data) // self.sector_size - 1
        if self._num_sectors < 0:
            raise CFBError("compound file has no sectors")

        difat = list(struct.unpack_from("<109I", data, 0x4C))
        seen_difat = set()
        next_difat = first_difat
        remaining = num_difat
        per_difat = self.sector_size // 4 - 1
        while next_difat not in (ENDOFCHAIN, FREESECT) and remaining > 0:
            if next_difat in seen_difat:
                raise CFBError("DIFAT chain contains a cycle")
            seen_difat.add(next_difat)
            sector = self._raw_sector(next_difat)
            values = struct.unpack("<%dI" % (self.sector_size // 4), sector)
            difat.extend(values[:per_difat])
            next_difat = values[per_difat]
            remaining -= 1
        fat_sector_ids = [sid for sid in difat if sid != FREESECT]
        if len(fat_sector_ids) < num_fat:
            raise CFBError("DIFAT lists %d FAT sectors, header declares %d"
                           % (len(fat_sector_ids), num_fat))
        fat_sector_ids = fat_sector_ids[:num_fat]

        fat: List[int] = []
        per_fat = self.sector_size // 4
        for sid in fat_sector_ids:
            fat.extend(struct.unpack("<%dI" % per_fat, self._raw_sector(sid)))
        self._fat = fat
        self._fat_sector_ids = fat_sector_ids

        # Directory chain.
        directory_bytes = self._read_chain_bytes(first_dir, "directory", self._fat, self.sector_size)
        entries: List[Optional[DirEntry]] = []
        for offset in range(0, len(directory_bytes), 128):
            chunk = directory_bytes[offset:offset + 128]
            if len(chunk) < 128:
                break
            name_len = struct.unpack_from("<H", chunk, 64)[0]
            obj_type = chunk[66]
            if obj_type == 0:
                entries.append(None)
                continue
            if name_len < 2 or name_len > 64 or name_len % 2:
                raise CFBError("directory entry %d has an invalid name length %d"
                               % (len(entries), name_len))
            raw_name = chunk[:name_len]
            if raw_name[-2:] != b"\x00\x00":
                raise CFBError("directory entry %d name is not NUL-terminated" % len(entries))
            if b"\x00\x00" in raw_name[:-2]:
                raise CFBError("directory entry %d name contains an embedded NUL" % len(entries))
            try:
                name = raw_name[:-2].decode("utf-16-le")
            except UnicodeDecodeError as exc:
                raise CFBError("directory entry %d name is not valid UTF-16" % len(entries)) from exc
            if obj_type not in (OBJ_STORAGE, OBJ_STREAM, OBJ_ROOT):
                raise CFBError("directory entry %d has an invalid object type %d"
                               % (len(entries), obj_type))
            color = chunk[67]
            if color not in (COLOR_RED, COLOR_BLACK):
                raise CFBError("directory entry %d has an invalid color flag %d" % (len(entries), color))
            left, right, child = struct.unpack_from("<III", chunk, 68)
            clsid = bytes(chunk[80:96])
            state_bits = struct.unpack_from("<I", chunk, 96)[0]
            creation, modified = struct.unpack_from("<QQ", chunk, 100)
            start = struct.unpack_from("<I", chunk, 116)[0]
            size = struct.unpack_from("<Q", chunk, 120)[0]
            entries.append(DirEntry(name=name, object_type=obj_type, color=color,
                                    left=left, right=right, child=child, clsid=clsid,
                                    state_bits=state_bits, creation_time=creation,
                                    modified_time=modified, start_sector=start,
                                    stream_size=size))
        if not entries or entries[0] is None:
            raise CFBError("compound file has no root directory entry")
        if entries[0].object_type != OBJ_ROOT:
            raise CFBError("directory entry 0 is not a root storage")
        self.entries = entries
        self.root_clsid = entries[0].clsid

        # Mini FAT and mini stream.
        if num_mfat:
            mini_fat_bytes = self._read_chain_bytes(first_mfat, "mini FAT", self._fat, self.sector_size)
            count = len(mini_fat_bytes) // 4
            self._mini_fat = list(struct.unpack("<%dI" % count, mini_fat_bytes[:count * 4]))
        else:
            self._mini_fat = []
        root_entry = entries[0]
        if root_entry.stream_size:
            self._mini_stream = self._read_chain_bytes(
                root_entry.start_sector, "mini stream", self._fat, self.sector_size,
                size=root_entry.stream_size)
        else:
            self._mini_stream = b""

        # Walk the directory tree and build paths.
        self._collect_paths()

    def _raw_sector(self, index: int) -> bytes:
        if index >= self._num_sectors:
            raise CFBError("sector %d is outside the file (%d sectors)" % (index, self._num_sectors))
        start = self.sector_size * (index + 1)
        return self.data[start:start + self.sector_size]

    def _chain(self, start: int, table: Sequence[int], what: str) -> List[int]:
        if start in (ENDOFCHAIN, FREESECT):
            return []
        chain: List[int] = []
        seen = set()
        current = start
        limit = len(table) + 1
        while current != ENDOFCHAIN:
            if current >= len(table) or current >= MAXREGSECT:
                raise CFBError("%s chain points to invalid sector 0x%08X" % (what, current))
            if current in seen or len(chain) > limit:
                raise CFBError("%s chain contains a cycle" % what)
            seen.add(current)
            chain.append(current)
            current = table[current]
        return chain

    def _read_chain_bytes(self, start: int, what: str, table: Sequence[int],
                          unit_size: int, size: Optional[int] = None) -> bytes:
        chain = self._chain(start, table, what)
        buffer = bytearray()
        for sid in chain:
            buffer += self._raw_sector(sid)
        if size is not None:
            if len(buffer) < size:
                raise CFBError("%s chain is shorter than its declared size %d" % (what, size))
            return bytes(buffer[:size])
        return bytes(buffer)

    def _collect_paths(self) -> None:
        self._paths = {}
        self._index_paths = {}
        self._children = {}
        visited_entries = set()

        def walk_storage(index: int, prefix: str) -> None:
            entry = self.entries[index]
            assert entry is not None
            children: List[int] = []
            stack: List[int] = []
            current = entry.child
            seen = set()
            while stack or current != NOSTREAM:
                while current != NOSTREAM:
                    if current in seen:
                        raise CFBError("directory tree contains a cycle at index %d" % current)
                    seen.add(current)
                    if current >= len(self.entries) or self.entries[current] is None:
                        raise CFBError("directory entry %d references missing child %d" % (index, current))
                    stack.append(current)
                    current = self.entries[current].left
                current = stack.pop()
                children.append(current)
                current = self.entries[current].right
            self._children[index] = children
            for child in children:
                if child in visited_entries:
                    raise CFBError("directory entry %d appears more than once in the tree" % child)
                visited_entries.add(child)
                child_entry = self.entries[child]
                assert child_entry is not None
                if not child_entry.name:
                    raise CFBError("directory entry %d has an empty name" % child)
                path = child_entry.name if not prefix else prefix + "/" + child_entry.name
                self._paths[path] = child_entry
                self._index_paths[child] = path
                if child_entry.is_storage:
                    walk_storage(child, path)

        root = self.entries[0]
        assert root is not None
        self._paths[""] = root
        self._index_paths[0] = ""
        visited_entries.add(0)
        walk_storage(0, "")

    # -- public access ------------------------------------------------------
    def walk(self) -> Iterator[Tuple[str, DirEntry]]:
        """Yield ``(path, entry)`` for every reachable entry, root included."""
        yield "", self.entries[0]  # type: ignore[misc]
        for path, entry in sorted(self._paths.items()):
            if path:
                yield path, entry

    def list_streams(self) -> List[str]:
        return sorted(path for path, entry in self._paths.items() if path and entry.is_stream)

    def list_storages(self) -> List[str]:
        return sorted(path for path, entry in self._paths.items() if path and entry.is_storage)

    def exists(self, path: str) -> bool:
        return self._normalise_path(path) in self._paths

    def entry(self, path: str) -> DirEntry:
        key = self._normalise_path(path)
        if key not in self._paths:
            raise KeyError("no such stream or storage: %r" % (path,))
        return self._paths[key]

    def get_clsid(self, path: str = "") -> bytes:
        return self.entry(path).clsid

    def stream_location(self, path: str) -> str:
        entry = self.entry(path)
        if not entry.is_stream:
            raise CFBError("%r is not a stream" % (path,))
        if entry.stream_size == 0:
            return "empty"
        return "mini" if entry.stream_size < self.mini_cutoff else "regular"

    def read_stream(self, path: str) -> bytes:
        key = self._normalise_path(path)
        if key not in self._paths:
            raise KeyError("no such stream: %r" % (path,))
        entry = self._paths[key]
        if not entry.is_stream:
            raise CFBError("%r is not a stream" % (path,))
        size = entry.stream_size
        if size == 0:
            return b""
        if size < self.mini_cutoff:
            return self._read_mini_stream(entry)
        return self._read_chain_bytes(entry.start_sector, "stream %r" % path, self._fat,
                                      self.sector_size, size=size)

    def _read_mini_stream(self, entry: DirEntry) -> bytes:
        chain = self._chain(entry.start_sector, self._mini_fat, "mini stream %r" % entry.name)
        buffer = bytearray()
        msize = self.mini_sector_size
        for sid in chain:
            offset = sid * msize
            end = offset + msize
            if end > len(self._mini_stream):
                raise CFBError("mini sector %d is outside the mini stream" % sid)
            buffer += self._mini_stream[offset:end]
        if len(buffer) < entry.stream_size:
            raise CFBError("mini stream chain for %r is shorter than %d bytes"
                           % (entry.name, entry.stream_size))
        return bytes(buffer[:entry.stream_size])

    @staticmethod
    def _normalise_path(path: str) -> str:
        if path is None:
            return ""
        return str(path).replace("\\", "/").strip("/")

    def as_tree(self) -> Storage:
        """Return a :class:`Storage` tree whose streams hold copies of the data."""
        root_entry = self.entries[0]
        assert root_entry is not None
        root = Storage(name=root_entry.name or "Root Entry", clsid=root_entry.clsid,
                       state_bits=root_entry.state_bits,
                       creation_time=root_entry.creation_time,
                       modified_time=root_entry.modified_time)

        def populate(index: int, storage: Storage) -> None:
            for child_index in self._children.get(index, []):
                child = self.entries[child_index]
                assert child is not None
                if child.is_storage:
                    sub = Storage(name=child.name, clsid=child.clsid,
                                  state_bits=child.state_bits,
                                  creation_time=child.creation_time,
                                  modified_time=child.modified_time)
                    storage.children[child.name] = sub
                    populate(child_index, sub)
                else:
                    storage.children[child.name] = self.read_stream(
                        self._index_paths[child_index])

        populate(0, root)
        return root

    def to_bytes(self, version: Optional[int] = None) -> bytes:
        """Rewrite the file through :func:`write_cfb` and return the new bytes."""
        tree = self.as_tree()
        return write_cfb(tree, version=version or self.major_version,
                         root_clsid=tree.clsid, mini_cutoff=self.mini_cutoff)

    # -- validation ---------------------------------------------------------
    def validate(self, strict: bool = False) -> Dict[str, List[str]]:
        """Check structural invariants; returns ``{'errors': [...], 'warnings': [...]}``.

        With ``strict=True`` the red-black balance and root colour of the
        directory trees are required as well; by default they are reported
        as warnings so that files from other Office writers stay readable.
        """
        errors: List[str] = []
        warnings: List[str] = []
        if self.major_version not in (3, 4):
            errors.append("unsupported version %d" % self.major_version)
        if self.mini_cutoff != MINI_STREAM_CUTOFF:
            warnings.append("mini stream cutoff is %d instead of %d"
                            % (self.mini_cutoff, MINI_STREAM_CUTOFF))
        if self.major_version == 3 and self._num_dir_sectors not in (0, 0xFFFFFFFF):
            warnings.append("version 3 file records %d directory sectors" % self._num_dir_sectors)
        # Validate every sibling tree.
        tree_errors, tree_warnings = _validate_rb_tree(self.entries, self.entries[0].child,
                                                       "root", strict=strict)
        errors.extend(tree_errors)
        warnings.extend(tree_warnings)
        for index, entry in enumerate(self.entries):
            if entry is None or not entry.is_storage or index == 0:
                continue
            tree_errors, tree_warnings = _validate_rb_tree(self.entries, entry.child,
                                                           "storage %r" % entry.name,
                                                           strict=strict)
            errors.extend(tree_errors)
            warnings.extend(tree_warnings)
        # Every entry should be reachable from the root.
        reachable = {id(e) for e in self._paths.values()}
        for index, entry in enumerate(self.entries):
            if entry is not None and id(entry) not in reachable:
                errors.append("directory entry %d (%r) is not reachable from the root"
                              % (index, entry.name))
        # Tree roots must be in range.
        for index, entry in enumerate(self.entries):
            if entry is None or not entry.is_storage:
                continue
            if entry.child != NOSTREAM and (entry.child >= len(self.entries)
                                            or self.entries[entry.child] is None):
                errors.append("storage %r has an out-of-range child" % entry.name)
        # Stream chains.
        for path, entry in self._paths.items():
            if not path or not entry.is_stream:
                continue
            try:
                if entry.stream_size == 0:
                    continue
                if entry.stream_size < self.mini_cutoff:
                    chain = self._chain(entry.start_sector, self._mini_fat,
                                        "mini stream %r" % path)
                    capacity = len(chain) * self.mini_sector_size
                else:
                    chain = self._chain(entry.start_sector, self._fat, "stream %r" % path)
                    capacity = len(chain) * self.sector_size
                if capacity < entry.stream_size:
                    errors.append("stream %r needs %d bytes but its chain holds %d"
                                  % (path, entry.stream_size, capacity))
                elif capacity - entry.stream_size >= self.mini_cutoff:
                    warnings.append("stream %r has a longer chain than its size requires" % path)
            except CFBError as exc:
                errors.append(str(exc))
        return {"errors": errors, "warnings": warnings}


def read_cfb(data: bytes) -> CompoundFile:
    """Parse ``data`` as a compound file."""
    return CompoundFile(data)


# ---------------------------------------------------------------------------
# Writer
# ---------------------------------------------------------------------------

def _serialise_dir_entry(entry: DirEntry) -> bytes:
    raw_name = entry.name.encode("utf-16-le") + b"\x00\x00"
    if len(raw_name) > 64:
        raise CFBError("directory entry name is too long: %r" % entry.name)
    buffer = bytearray(128)
    buffer[:len(raw_name)] = raw_name
    struct.pack_into("<H", buffer, 64, len(raw_name))
    buffer[66] = entry.object_type
    buffer[67] = entry.color
    struct.pack_into("<III", buffer, 68, entry.left, entry.right, entry.child)
    if len(entry.clsid) != 16:
        raise CFBError("a CLSID must be 16 bytes")
    buffer[80:96] = entry.clsid
    struct.pack_into("<I", buffer, 96, entry.state_bits)
    struct.pack_into("<Q", buffer, 100, entry.creation_time)
    struct.pack_into("<Q", buffer, 108, entry.modified_time)
    struct.pack_into("<I", buffer, 116, entry.start_sector)
    struct.pack_into("<Q", buffer, 120, entry.stream_size)
    return bytes(buffer)


def _ceil_div(value: int, divisor: int) -> int:
    return (value + divisor - 1) // divisor if value > 0 else 0


def write_cfb(tree: Union[Storage, Mapping[str, Any]], *,
              version: int = 3, root_clsid: Optional[Any] = None,
              mini_cutoff: int = MINI_STREAM_CUTOFF) -> bytes:
    """Serialise ``tree`` into compound file bytes.

    ``version`` must be 3 (512-byte sectors) or 4 (4096-byte sectors).
    ``root_clsid`` overrides the root storage CLSID (as 16 bytes or a GUID
    string); when omitted, ``Storage.clsid`` is used.
    """
    if version not in (3, 4):
        raise CFBError("unsupported compound file version %r" % (version,))
    if mini_cutoff != MINI_STREAM_CUTOFF:
        raise CFBError("the mini stream cutoff must be %d" % MINI_STREAM_CUTOFF)
    sector_size = V3_SECTOR_SIZE if version == 3 else V4_SECTOR_SIZE
    per_fat = sector_size // 4
    entries_per_dir_sector = sector_size // 128

    root = _normalise_tree(tree, root_clsid, "Root Entry")
    root.object_type = OBJ_ROOT
    root.clsid = _as_clsid(root.clsid)

    # Assign directory indices in deterministic pre-order (sorted children).
    entries: List[_BuildNode] = []
    counter = 0

    def assign(node: _BuildNode) -> None:
        nonlocal counter
        node.index = counter
        counter += 1
        entries.append(node)
        for child in node.children:
            assign(child)

    assign(root)

    # Build the sibling red-black trees.
    root_tree = _build_sibling_tree(root.children)
    root.left = root.right = None
    root.parent = None
    root.color = COLOR_RED  # colour of the root entry itself is irrelevant

    tree_roots: Dict[int, Optional[_BuildNode]] = {root.index: root_tree}
    for node in entries:
        if node.is_storage and node is not root:
            for child in node.children:
                child.left = child.right = child.parent = None
            tree_root = _build_sibling_tree(node.children)
            if tree_root is not None:
                tree_root.color = COLOR_BLACK
            tree_roots[node.index] = tree_root

    # Check stream sizes before layout.
    for node in entries:
        if not node.is_storage:
            node.stream_size = len(node.data)
            if version == 3 and node.stream_size > _MAX_V3_STREAM_SIZE:
                raise CFBError("stream %r exceeds the version 3 size limit" % node.name)

    # Lay out streams: regular sectors first, then the mini stream, mini FAT,
    # directory, FAT and DIFAT sectors.
    next_sector = 0

    def allocate_chain(count: int) -> List[int]:
        nonlocal next_sector
        sectors = list(range(next_sector, next_sector + count))
        next_sector += count
        return sectors

    regular_placements: List[Tuple[_BuildNode, List[int]]] = []
    mini_buffer = bytearray()
    mini_fat: List[int] = []

    for node in entries:
        if node.is_storage:
            continue
        size = node.stream_size
        if size == 0:
            node.start_sector = ENDOFCHAIN
            continue
        if size < mini_cutoff:
            count = _ceil_div(size, MINI_SECTOR_SIZE)
            first_mini = len(mini_fat)
            for i in range(count):
                mini_fat.append(first_mini + i + 1 if i + 1 < count else ENDOFCHAIN)
            mini_buffer += node.data
            pad = first_mini * MINI_SECTOR_SIZE + count * MINI_SECTOR_SIZE - len(mini_buffer)
            if pad:
                mini_buffer += b"\x00" * pad
            node.start_sector = first_mini
        else:
            count = _ceil_div(size, sector_size)
            node.start_sector = next_sector
            sectors = allocate_chain(count)
            regular_placements.append((node, sectors))

    mini_total = len(mini_buffer)
    root.stream_size = mini_total
    if mini_total:
        mini_sector_count = _ceil_div(mini_total, sector_size)
        root.start_sector = next_sector
        mini_stream_sectors = allocate_chain(mini_sector_count)
    else:
        root.start_sector = ENDOFCHAIN
        mini_stream_sectors = []

    minifat_sector_count = _ceil_div(len(mini_fat) * 4, sector_size)
    if minifat_sector_count:
        first_mfat = next_sector
        minifat_sectors = allocate_chain(minifat_sector_count)
    else:
        first_mfat = ENDOFCHAIN
        minifat_sectors = []

    dir_entry_count = len(entries)
    dir_sector_count = _ceil_div(dir_entry_count, entries_per_dir_sector)
    first_dir = next_sector
    dir_sectors = allocate_chain(dir_sector_count)

    # Solve for the FAT and DIFAT sector counts (adding them changes the total).
    fat_sector_count = 1
    difat_sector_count = 0
    for _ in range(1000):
        difat_sector_count = (0 if fat_sector_count <= 109
                              else _ceil_div(fat_sector_count - 109, per_fat - 1))
        total = next_sector + fat_sector_count + difat_sector_count
        needed = _ceil_div(total, per_fat)
        if needed == fat_sector_count:
            break
        fat_sector_count = needed
    else:  # pragma: no cover - defensive
        raise CFBError("could not size the FAT")

    fat_table = [FREESECT] * (fat_sector_count * per_fat)

    def mark_chain(sectors: List[int]) -> None:
        for i, sid in enumerate(sectors):
            fat_table[sid] = sectors[i + 1] if i + 1 < len(sectors) else ENDOFCHAIN

    for _node, sectors in regular_placements:
        mark_chain(sectors)
    mark_chain(mini_stream_sectors)
    mark_chain(minifat_sectors)
    mark_chain(dir_sectors)

    first_fat = next_sector
    fat_ids = list(range(first_fat, first_fat + fat_sector_count))
    for sid in fat_ids:
        fat_table[sid] = FATSECT
    first_difat = first_fat + fat_sector_count if difat_sector_count else ENDOFCHAIN
    difat_ids = list(range(first_fat + fat_sector_count,
                           first_fat + fat_sector_count + difat_sector_count))
    for sid in difat_ids:
        fat_table[sid] = DIFSECT

    total_sectors = first_fat + fat_sector_count + difat_sector_count
    if len(fat_table) < total_sectors:
        raise CFBError("internal error: FAT is smaller than the file")

    # Directory entries.
    dir_bytes = bytearray()
    for node in entries:
        if node is root:
            entry = DirEntry(name=node.name, object_type=OBJ_ROOT, color=COLOR_RED,
                             left=NOSTREAM, right=NOSTREAM,
                             child=(tree_roots[root.index].index
                                    if tree_roots[root.index] is not None else NOSTREAM),
                             clsid=node.clsid, state_bits=node.state_bits,
                             creation_time=node.creation_time, modified_time=node.modified_time,
                             start_sector=node.start_sector, stream_size=node.stream_size)
        elif node.is_storage:
            tree_root = tree_roots.get(node.index)
            entry = DirEntry(name=node.name, object_type=OBJ_STORAGE, color=node.color,
                             left=_index_or_nostream(node.left), right=_index_or_nostream(node.right),
                             child=(tree_root.index if tree_root is not None else NOSTREAM),
                             clsid=node.clsid, state_bits=node.state_bits,
                             creation_time=node.creation_time, modified_time=node.modified_time,
                             start_sector=0, stream_size=0)
        else:
            entry = DirEntry(name=node.name, object_type=OBJ_STREAM, color=node.color,
                             left=_index_or_nostream(node.left), right=_index_or_nostream(node.right),
                             child=NOSTREAM, clsid=b"\x00" * 16, state_bits=0,
                             creation_time=node.creation_time, modified_time=node.modified_time,
                             start_sector=node.start_sector, stream_size=node.stream_size)
        dir_bytes += _serialise_dir_entry(entry)
    padded_entries = dir_sector_count * entries_per_dir_sector
    dir_bytes += b"\x00" * (padded_entries * 128 - len(dir_bytes))

    # Assemble the sector area.
    sectors = bytearray(total_sectors * sector_size)

    def put_sector(sector_index: int, payload: bytes) -> None:
        offset = sector_index * sector_size
        sectors[offset:offset + len(payload)] = payload

    for node, chain in regular_placements:
        data = node.data
        for i, sid in enumerate(chain):
            chunk = data[i * sector_size:(i + 1) * sector_size]
            put_sector(sid, chunk.ljust(sector_size, b"\x00"))
    for i, sid in enumerate(mini_stream_sectors):
        chunk = mini_buffer[i * sector_size:(i + 1) * sector_size]
        put_sector(sid, chunk.ljust(sector_size, b"\x00"))
    if minifat_sectors:
        mfat_bytes = struct.pack("<%dI" % len(mini_fat), *mini_fat) if mini_fat else b""
        mfat_bytes = mfat_bytes.ljust(minifat_sector_count * sector_size, b"\xff")
        for i, sid in enumerate(minifat_sectors):
            put_sector(sid, mfat_bytes[i * sector_size:(i + 1) * sector_size])
    for i, sid in enumerate(dir_sectors):
        put_sector(sid, bytes(dir_bytes[i * sector_size:(i + 1) * sector_size]))

    fat_bytes = struct.pack("<%dI" % len(fat_table), *fat_table)
    for i, sid in enumerate(fat_ids):
        put_sector(sid, fat_bytes[i * sector_size:(i + 1) * sector_size])

    # DIFAT sectors.
    difat_all = list(fat_ids)
    if difat_sector_count:
        entries_per_difat = per_fat - 1
        cursor = 109  # the header DIFAT array holds the first 109 FAT sector ids
        for i, sid in enumerate(difat_ids):
            chunk = difat_all[cursor:cursor + entries_per_difat]
            cursor += entries_per_difat
            values = list(chunk) + [FREESECT] * (entries_per_difat - len(chunk))
            next_id = difat_ids[i + 1] if i + 1 < len(difat_ids) else ENDOFCHAIN
            values.append(next_id)
            put_sector(sid, struct.pack("<%dI" % per_fat, *values))

    # Header.
    header = bytearray(HEADER_SIZE)
    header[0:8] = CFB_SIGNATURE
    struct.pack_into("<H", header, 0x18, 0x003E)
    struct.pack_into("<H", header, 0x1A, version)
    struct.pack_into("<H", header, 0x1C, 0xFFFE)
    struct.pack_into("<H", header, 0x1E, 9 if version == 3 else 12)
    struct.pack_into("<H", header, 0x20, 6)
    struct.pack_into("<I", header, 0x28, dir_sector_count if version == 4 else 0)
    struct.pack_into("<I", header, 0x2C, fat_sector_count)
    struct.pack_into("<I", header, 0x30, first_dir)
    struct.pack_into("<I", header, 0x34, 0)
    struct.pack_into("<I", header, 0x38, mini_cutoff)
    struct.pack_into("<I", header, 0x3C, first_mfat)
    struct.pack_into("<I", header, 0x40, minifat_sector_count)
    struct.pack_into("<I", header, 0x44, first_difat)
    struct.pack_into("<I", header, 0x48, difat_sector_count)
    header_difat = list(fat_ids[:109]) + [FREESECT] * (109 - min(109, len(fat_ids)))
    struct.pack_into("<109I", header, 0x4C, *header_difat)

    out = bytearray(header)
    if sector_size > HEADER_SIZE:
        out += b"\x00" * (sector_size - HEADER_SIZE)
    out += sectors
    return bytes(out)


def _index_or_nostream(node: Optional[_BuildNode]) -> int:
    return NOSTREAM if node is None else node.index
