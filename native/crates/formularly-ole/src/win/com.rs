//! Windows helpers shared by the COM objects: wide strings, global memory,
//! clipboard format registration and the message pump.

use crate::protocol::{
    ClipboardFormats, CLIPBOARD_FORMAT, CLIPBOARD_FORMAT_ALIAS, CLSID_U128, LATEX_CLIPBOARD_FORMAT,
    PNG_CLIPBOARD_FORMAT, PREVIEW_CLIPBOARD_FORMAT, SVG_CLIPBOARD_FORMAT,
};
use windows::core::{GUID, PCWSTR, PWSTR};
use windows::Win32::Foundation::HGLOBAL;
use windows::Win32::System::Com::CoTaskMemAlloc;
use windows::Win32::System::DataExchange::RegisterClipboardFormatW;
use windows::Win32::System::Memory::{
    GlobalAlloc, GlobalLock, GlobalSize, GlobalUnlock, GMEM_MOVEABLE, GMEM_ZEROINIT,
};
use windows::Win32::UI::WindowsAndMessaging::{
    DispatchMessageW, PeekMessageW, TranslateMessage, MSG, PM_REMOVE, WM_QUIT,
};

/// The class identifier of the equation object as a Windows `GUID`.
pub const CLSID_GUID: GUID = GUID::from_u128(CLSID_U128);

/// NUL-terminated UTF-16 text for Win32 calls.
pub fn wide(text: &str) -> Vec<u16> {
    text.encode_utf16().chain(std::iter::once(0)).collect()
}

/// Read a NUL-terminated UTF-16 string owned by the caller.
///
/// # Safety
/// `ptr` must be null or point to a NUL-terminated UTF-16 buffer.
pub unsafe fn wide_to_string(ptr: PCWSTR) -> String {
    if ptr.is_null() {
        return String::new();
    }
    ptr.to_string().unwrap_or_default()
}

/// Allocate a moveable `HGLOBAL` and copy `bytes` into it.
///
/// # Safety
/// The returned handle must be freed with `GlobalFree` or handed to OLE
/// through a `STGMEDIUM`.
pub unsafe fn alloc_hglobal(bytes: &[u8]) -> windows::core::Result<HGLOBAL> {
    let len = bytes.len().max(1);
    let handle = GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, len)?;
    let ptr = GlobalLock(handle);
    if ptr.is_null() {
        return Err(windows::core::Error::from(windows::Win32::Foundation::E_OUTOFMEMORY));
    }
    if !bytes.is_empty() {
        std::ptr::copy_nonoverlapping(bytes.as_ptr(), ptr as *mut u8, bytes.len());
    }
    let _ = GlobalUnlock(handle);
    Ok(handle)
}

/// Copy a `#[repr(C)]` value into a fresh `HGLOBAL`.
///
/// # Safety
/// `value` must point to a valid value for the duration of the call.
pub unsafe fn alloc_hglobal_value<T: Copy>(value: &T) -> windows::core::Result<HGLOBAL> {
    let bytes = std::slice::from_raw_parts(
        (value as *const T) as *const u8,
        std::mem::size_of::<T>(),
    );
    alloc_hglobal(bytes)
}

/// Copy the bytes of an `HGLOBAL` into a `Vec`.
///
/// # Safety
/// `handle` must be a valid global memory handle.
pub unsafe fn copy_from_hglobal(handle: HGLOBAL) -> Option<Vec<u8>> {
    if handle.0.is_null() {
        return None;
    }
    let size = GlobalSize(handle);
    if size == 0 {
        return Some(Vec::new());
    }
    let ptr = GlobalLock(handle);
    if ptr.is_null() {
        return None;
    }
    let out = std::slice::from_raw_parts(ptr as *const u8, size).to_vec();
    let _ = GlobalUnlock(handle);
    Some(out)
}

/// Allocate a NUL-terminated UTF-16 string with the COM allocator.
///
/// # Safety
/// The returned pointer must be freed with `CoTaskMemFree` (OLE does this for
/// verb names and user type strings).
pub unsafe fn co_task_string(text: &str) -> PWSTR {
    let units: Vec<u16> = text.encode_utf16().chain(std::iter::once(0)).collect();
    let bytes = units.len() * std::mem::size_of::<u16>();
    let ptr = CoTaskMemAlloc(bytes) as *mut u16;
    if ptr.is_null() {
        return PWSTR::null();
    }
    std::ptr::copy_nonoverlapping(units.as_ptr(), ptr, units.len());
    PWSTR(ptr)
}

/// Register the clipboard format names used by the data object and return
/// their numeric identifiers.
pub fn register_clipboard_formats() -> ClipboardFormats {
    unsafe fn register(name: &str, fallback: u16) -> u16 {
        let buf = wide(name);
        let id = RegisterClipboardFormatW(PCWSTR(buf.as_ptr()));
        if id == 0 || id > u16::MAX as u32 {
            fallback
        } else {
            id as u16
        }
    }
    unsafe {
        ClipboardFormats {
        equation: register(CLIPBOARD_FORMAT_ALIAS, 0xC000),
        equation_data: register(CLIPBOARD_FORMAT, 0xC001),
        preview: register(PREVIEW_CLIPBOARD_FORMAT, 0xC002),
        latex: register(LATEX_CLIPBOARD_FORMAT, 0xC003),
        png: register(PNG_CLIPBOARD_FORMAT, 0xC004),
        svg: register(SVG_CLIPBOARD_FORMAT, 0xC005),
        }
    }
}

/// Process pending messages without blocking.
///
/// A `WM_QUIT` seen while pumping is posted again so the main loop still
/// terminates.
pub fn pump_messages() {
    unsafe {
        let mut message = MSG::default();
        let mut remaining = 128;
        while PeekMessageW(&mut message, None, 0, 0, PM_REMOVE).0 != 0 {
            if message.message == WM_QUIT {
                windows::Win32::UI::WindowsAndMessaging::PostQuitMessage(message.wParam.0 as i32);
                break;
            }
            let _ = TranslateMessage(&message);
            DispatchMessageW(&message);
            remaining -= 1;
            if remaining <= 0 {
                break;
            }
        }
    }
}

/// Copy a byte slice into a fresh `HGLOBAL` (convenience wrapper).
pub fn global_from_bytes(bytes: &[u8]) -> windows::core::Result<HGLOBAL> {
    unsafe { alloc_hglobal(bytes) }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wide_strings_are_nul_terminated() {
        let text = wide("Formularly");
        assert_eq!(text.len(), 11);
        assert_eq!(text[10], 0);
        assert_eq!(text[0], 'F' as u16);
        assert_eq!(wide("").len(), 1);
    }

    #[test]
    fn global_memory_round_trips() {
        unsafe {
            let handle = alloc_hglobal(b"equation-bytes").unwrap();
            let copy = copy_from_hglobal(handle).unwrap();
            assert!(copy.starts_with(b"equation-bytes"));
            let _ = windows::Win32::Foundation::GlobalFree(handle);
        }
    }

    #[test]
    fn task_strings_are_nul_terminated() {
        unsafe {
            let pointer = co_task_string("&Open");
            assert!(!pointer.is_null());
            assert_eq!(pointer.to_string().unwrap(), "&Open");
            assert_eq!(*pointer.0.add(5), 0);
            windows::Win32::System::Com::CoTaskMemFree(Some(pointer.0 as *const core::ffi::c_void));
        }
    }
}
