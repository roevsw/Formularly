"""Windows system clipboard bridge built on ``ctypes`` (standard library only).

The codecs in this package produce plain ``{flavour: bytes}`` maps.  This
module is the thin adapter that writes those maps to the Windows clipboard and
reads one back, so Word, PowerPoint, browsers and Formularly itself see the
formats they understand.  On other systems :func:`available` is ``False`` and
the clipboard functions raise :class:`RuntimeError`; applications there hand
the same flavour maps to their own toolkit.
"""
from __future__ import annotations

import ctypes
import os
import time
from typing import Any, Dict, List, Mapping, Optional

from . import formats
from .clipboard import ParsedClipboard, build_windows_payload, parse_flavours

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

if os.name == "nt":  # pragma: no cover - runs on Windows only
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    _kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    _kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalLock.restype = ctypes.c_void_p
    _kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalUnlock.restype = wintypes.BOOL
    _kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalFree.restype = wintypes.HGLOBAL
    _kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
    _kernel32.GlobalSize.restype = ctypes.c_size_t
    _user32.OpenClipboard.argtypes = [wintypes.HWND]
    _user32.OpenClipboard.restype = wintypes.BOOL
    _user32.CloseClipboard.restype = wintypes.BOOL
    _user32.EmptyClipboard.restype = wintypes.BOOL
    _user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    _user32.SetClipboardData.restype = wintypes.HANDLE
    _user32.GetClipboardData.argtypes = [wintypes.UINT]
    _user32.GetClipboardData.restype = wintypes.HANDLE
    _user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
    _user32.EnumClipboardFormats.restype = wintypes.UINT
    _user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    _user32.RegisterClipboardFormatW.restype = wintypes.UINT
    _user32.GetClipboardFormatNameW.argtypes = [wintypes.UINT, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetClipboardFormatNameW.restype = ctypes.c_int
else:
    _user32 = None
    _kernel32 = None


def available() -> bool:
    """True when the Windows clipboard API can be called from this process."""
    return _user32 is not None and _kernel32 is not None


def _require_windows() -> None:
    if not available():
        raise RuntimeError("the system clipboard bridge is only available on Windows")


def _open(hwnd: Optional[int] = None, retries: int = 20, delay: float = 0.02) -> None:
    _require_windows()
    for _ in range(max(1, retries)):
        if _user32.OpenClipboard(hwnd):
            return
        time.sleep(delay)
    raise OSError("could not open the Windows clipboard (error %d)" % ctypes.get_last_error())


def _close() -> None:
    if _user32 is not None:
        _user32.CloseClipboard()


def _format_id(name: str) -> int:
    if name == "Unicode Text":
        return CF_UNICODETEXT
    fmt = _user32.RegisterClipboardFormatW(name)
    if not fmt:
        raise OSError("could not register clipboard format %r" % (name,))
    return fmt


def _format_name(fmt: int) -> Optional[str]:
    if fmt == CF_UNICODETEXT:
        return "Unicode Text"
    buffer = ctypes.create_unicode_buffer(256)
    length = _user32.GetClipboardFormatNameW(fmt, buffer, 256)
    if length <= 0:
        return None
    return buffer.value


def set_clipboard(flavours: Mapping[str, Any], *, hwnd: Optional[int] = None) -> List[str]:
    """Write canonical flavours to the Windows clipboard; returns the format names set."""
    _require_windows()
    win = formats.to_windows_clipboard(flavours)
    _open(hwnd)
    written: List[str] = []
    try:
        if not _user32.EmptyClipboard():
            raise OSError("could not empty the Windows clipboard (error %d)" % ctypes.get_last_error())
        for name, data in win.items():
            if isinstance(data, str):
                data = data.encode("utf-8")
            payload = bytes(data)
            fmt = _format_id(name)
            handle = _kernel32.GlobalAlloc(GMEM_MOVEABLE, max(1, len(payload)))
            if not handle:
                raise MemoryError("GlobalAlloc failed for clipboard format %r" % (name,))
            pointer = _kernel32.GlobalLock(handle)
            if not pointer:
                _kernel32.GlobalFree(handle)
                raise MemoryError("GlobalLock failed for clipboard format %r" % (name,))
            try:
                if payload:
                    ctypes.memmove(pointer, payload, len(payload))
            finally:
                _kernel32.GlobalUnlock(handle)
            if not _user32.SetClipboardData(fmt, handle):
                _kernel32.GlobalFree(handle)
                raise OSError("SetClipboardData failed for clipboard format %r (error %d)"
                              % (name, ctypes.get_last_error()))
            written.append(name)
        return written
    finally:
        _close()


def get_clipboard(*, hwnd: Optional[int] = None) -> Dict[str, bytes]:
    """Read every named format on the Windows clipboard as bytes."""
    _require_windows()
    _open(hwnd)
    out: Dict[str, bytes] = {}
    try:
        fmt = 0
        while True:
            fmt = _user32.EnumClipboardFormats(fmt)
            if not fmt:
                break
            name = _format_name(fmt)
            if not name:
                continue
            handle = _user32.GetClipboardData(fmt)
            if not handle:
                continue
            pointer = _kernel32.GlobalLock(handle)
            if not pointer:
                continue
            try:
                size = int(_kernel32.GlobalSize(handle))
                raw = ctypes.string_at(pointer, size) if size else b""
            finally:
                _kernel32.GlobalUnlock(handle)
            if name not in ("PNG", "Unicode Text"):
                raw = raw.rstrip(b"\x00")
            out[name] = raw
        return out
    finally:
        _close()


def copy_payload(payload: Any, *, png: Optional[bytes] = None, svg: Optional[bytes] = None,
                 hwnd: Optional[int] = None, **kwargs: Any) -> List[str]:
    """Put one equation on the Windows clipboard in every flavour."""
    flavours = build_windows_payload(payload, png=png, svg=svg, **kwargs)
    return set_clipboard(flavours, hwnd=hwnd)


def paste_payload(*, hwnd: Optional[int] = None, converters: Optional[Dict[str, Any]] = None) -> ParsedClipboard:
    """Read an equation from the Windows clipboard (legacy formats included)."""
    return parse_flavours(get_clipboard(hwnd=hwnd), converters=converters, platform="windows")


def clear_clipboard(*, hwnd: Optional[int] = None) -> None:
    """Empty the Windows clipboard."""
    _require_windows()
    _open(hwnd)
    try:
        if not _user32.EmptyClipboard():
            raise OSError("could not empty the Windows clipboard (error %d)" % ctypes.get_last_error())
    finally:
        _close()


def describe_clipboard(*, hwnd: Optional[int] = None) -> Dict[str, int]:
    """Format names and byte counts currently on the Windows clipboard."""
    return {name: len(data) for name, data in get_clipboard(hwnd=hwnd).items()}


__all__ = [
    "available", "set_clipboard", "get_clipboard", "copy_payload", "paste_payload",
    "clear_clipboard", "describe_clipboard", "CF_UNICODETEXT",
]
