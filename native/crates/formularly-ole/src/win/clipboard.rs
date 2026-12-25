//! Putting a Formularly equation on the Windows clipboard as an embedded OLE
//! object, together with the formats other programs use for pictures and text.
//!
//! Paste into Word or PowerPoint reads `Embed Source` (a complete OLE compound
//! file) and `Object Descriptor`; the same clipboard item also carries the
//! vector EMF picture (programs that take pictures paste that) and the LaTeX
//! source and equation data in Formularly's own formats.
//!
//! Like the classic editor, the item carries no `PNG` and no plain text. Measured with
//! Microsoft 365 on Windows 11: with a `PNG` item Word's Paste inserts that
//! bitmap instead of the embedded object, and with `CF_UNICODETEXT`/`CF_TEXT`
//! PowerPoint's Paste inserts the text; without them both insert a
//! `Formularly.Equation` object. Text is copied with the separate Copy LaTeX
//! command.

use crate::oleobject::{build_object_from_payload, ODT_CF_METAFILE};
use crate::protocol::{
    CLIPBOARD_FORMAT, CLIPBOARD_FORMAT_ALIAS, LATEX_CLIPBOARD_FORMAT, USER_TYPE,
};
use std::collections::BTreeMap;
use windows::core::{PCWSTR, Result as WinResult};
use windows::Win32::Foundation::{GlobalFree, HANDLE, HGLOBAL, HWND};
use windows::Win32::Graphics::Gdi::{DeleteEnhMetaFile, SetEnhMetaFileBits};
use windows::Win32::System::DataExchange::{
    CloseClipboard, EmptyClipboard, OpenClipboard, RegisterClipboardFormatW, SetClipboardData,
};
use windows::Win32::System::Ole::OBJECTDESCRIPTOR;

const CF_ENHMETAFILE_FORMAT: u32 = 14;

/// Everything needed to place one equation on the clipboard.
pub struct ClipboardEquation<'a> {
    pub payload_json: &'a str,
    pub emf: &'a [u8],
    pub latex: &'a str,
    pub title: &'a str,
    pub width_pt: f64,
    pub height_pt: f64,
}

fn wide(text: &str) -> Vec<u16> {
    text.encode_utf16().chain(std::iter::once(0)).collect()
}

unsafe fn register(name: &str) -> u32 {
    let buffer = wide(name);
    RegisterClipboardFormatW(PCWSTR(buffer.as_ptr()))
}

unsafe fn alloc_hglobal(bytes: &[u8]) -> WinResult<HGLOBAL> {
    crate::win::com::alloc_hglobal(bytes)
}

unsafe fn put_hglobal(format: u32, bytes: &[u8]) -> Result<(), String> {
    let handle = alloc_hglobal(bytes).map_err(|error| format!("GlobalAlloc failed: {error}"))?;
    let result = SetClipboardData(format, HANDLE(handle.0));
    if result.is_err() {
        let _ = GlobalFree(handle);
        return Err(format!("SetClipboardData(0x{format:04X}) failed: {}", result.err().unwrap()));
    }
    Ok(())
}

fn object_descriptor(width_pt: f64, height_pt: f64) -> Vec<u8> {
    let mut out = Vec::new();
    let descriptor = OBJECTDESCRIPTOR {
        cbSize: std::mem::size_of::<OBJECTDESCRIPTOR>() as u32,
        clsid: windows::core::GUID::from_u128(crate::protocol::CLSID_U128),
        dwDrawAspect: crate::protocol::DVASPECT_CONTENT,
        sizel: windows::Win32::Foundation::SIZE {
            cx: crate::protocol::pt_to_himetric(width_pt),
            cy: crate::protocol::pt_to_himetric(height_pt),
        },
        pointl: windows::Win32::Foundation::POINTL { x: 0, y: 0 },
        dwStatus: 0,
        dwFullUserTypeName: 0,
        dwSrcOfCopy: 0,
    };
    // The structure is plain little-endian data; append the UTF-16 strings and
    // record their offsets from the start of the descriptor.
    let base = descriptor.cbSize as usize;
    let user_name = USER_TYPE;
    let source = "Formularly";
    let user_offset = base;
    let source_offset = user_offset + wide(user_name).len() * 2;
    let raw = unsafe {
        std::slice::from_raw_parts(
            (&descriptor as *const OBJECTDESCRIPTOR) as *const u8,
            base,
        )
    };
    out.extend_from_slice(raw);
    // Patch the two offsets (fields at bytes 44 and 48 on both 32/64-bit).
    if out.len() >= 52 {
        out[44..48].copy_from_slice(&(user_offset as u32).to_le_bytes());
        out[48..52].copy_from_slice(&(source_offset as u32).to_le_bytes());
    }
    for unit in wide(user_name) {
        out.extend_from_slice(&unit.to_le_bytes());
    }
    for unit in wide(source) {
        out.extend_from_slice(&unit.to_le_bytes());
    }
    out
}

fn utf16_bytes(text: &str) -> Vec<u8> {
    let mut out = Vec::new();
    for unit in text.encode_utf16() {
        out.extend_from_slice(&unit.to_le_bytes());
    }
    out.extend_from_slice(&[0, 0]);
    out
}

/// Place one equation on the Windows clipboard.
///
/// Returns `Ok(())` once every format has been written; on error the clipboard
/// is left unchanged as far as possible and the message explains which step
/// failed.
pub fn copy_equation(item: &ClipboardEquation<'_>) -> Result<(), String> {
    let payload: serde_json::Value = serde_json::from_str(item.payload_json)
        .map_err(|error| format!("invalid equation payload: {error}"))?;
    let ole_bytes = build_object_from_payload(
        &payload,
        Some(item.emf),
        3,
        &BTreeMap::new(),
        ODT_CF_METAFILE,
    )
    .map_err(|error| format!("could not build the embedded object: {}", error.0))?;
    let descriptor = object_descriptor(item.width_pt, item.height_pt);
    let title = if item.title.trim().is_empty() {
        "Formularly Equation"
    } else {
        item.title.trim()
    };

    unsafe {
        let mut opened = false;
        for attempt in 0..12 {
            if OpenClipboard(HWND(std::ptr::null_mut())).is_ok() {
                opened = true;
                break;
            }
            if attempt < 11 {
                std::thread::sleep(std::time::Duration::from_millis(25));
            }
        }
        if !opened {
            return Err("the clipboard is busy (OpenClipboard failed)".to_string());
        }
        let result = (|| -> Result<(), String> {
            EmptyClipboard().map_err(|error| format!("EmptyClipboard failed: {error}"))?;

            // Word and PowerPoint paste these two formats as an editable
            // Formularly.Equation object with its vector picture and data.
            let embed_source = register("Embed Source");
            let object_descriptor = register("Object Descriptor");
            if embed_source == 0 || object_descriptor == 0 {
                return Err("RegisterClipboardFormatW failed for the OLE formats".to_string());
            }
            put_hglobal(embed_source, &ole_bytes)?;
            put_hglobal(object_descriptor, &descriptor)?;

            // Other programs get the vector picture, PNG, text and LaTeX.
            let enh = SetEnhMetaFileBits(item.emf);
            if enh.0.is_null() {
                return Err("SetEnhMetaFileBits failed".to_string());
            }
            let enh_set = SetClipboardData(CF_ENHMETAFILE_FORMAT, HANDLE(enh.0));
            if enh_set.is_err() {
                let _ = DeleteEnhMetaFile(enh);
                return Err(format!(
                    "SetClipboardData(CF_ENHMETAFILE) failed: {}",
                    enh_set.err().unwrap()
                ));
            }
            put_hglobal(register(CLIPBOARD_FORMAT), item.payload_json.as_bytes())?;
            put_hglobal(register(CLIPBOARD_FORMAT_ALIAS), item.payload_json.as_bytes())?;
            put_hglobal(register(LATEX_CLIPBOARD_FORMAT), item.latex.as_bytes())?;
            // The equation title helps shells and paste dialogs name the item.
            put_hglobal(register("Formularly Equation Title"), &utf16_bytes(title))?;
            Ok(())
        })();
        let _ = CloseClipboard();
        result
    }
}

/// Read the Formularly equation data that a Formularly copy left on the
/// clipboard, so Paste inside Formularly gets the equation back (the item
/// carries no plain text by design, and a web page cannot read Formularly's
/// own clipboard formats). `Ok(None)` when the clipboard holds no Formularly
/// equation, for example after something else was copied.
#[cfg(windows)]
pub fn read_equation_payload() -> Result<Option<String>, String> {
    use windows::Win32::System::DataExchange::{GetClipboardData, IsClipboardFormatAvailable};
    unsafe {
        let format = register(CLIPBOARD_FORMAT);
        if format == 0 {
            return Err("RegisterClipboardFormatW failed".to_string());
        }
        if IsClipboardFormatAvailable(format).is_err() {
            return Ok(None);
        }
        let mut opened = false;
        for attempt in 0..12 {
            if OpenClipboard(HWND(std::ptr::null_mut())).is_ok() {
                opened = true;
                break;
            }
            if attempt < 11 {
                std::thread::sleep(std::time::Duration::from_millis(25));
            }
        }
        if !opened {
            return Err("the clipboard is busy (OpenClipboard failed)".to_string());
        }
        let result = (|| -> Result<Option<String>, String> {
            let handle = match GetClipboardData(format) {
                Ok(handle) => handle,
                Err(_) => return Ok(None),
            };
            let bytes = crate::win::com::copy_from_hglobal(HGLOBAL(handle.0)).unwrap_or_default();
            let end = bytes.iter().rposition(|byte| *byte != 0).map(|i| i + 1).unwrap_or(0);
            let text = String::from_utf8(bytes[..end].to_vec())
                .map_err(|_| "the clipboard equation data is not UTF-8".to_string())?;
            Ok(if text.trim().is_empty() { None } else { Some(text) })
        })();
        let _ = CloseClipboard();
        result
    }
}

/// Non-Windows builds do not have this clipboard bridge.
#[cfg(not(windows))]
pub fn read_equation_payload() -> Result<Option<String>, String> {
    Ok(None)
}

/// Non-Windows builds do not have this clipboard bridge.
#[cfg(not(windows))]
pub fn copy_equation(_item: &ClipboardEquation<'_>) -> Result<(), String> {
    Err("the OLE clipboard bridge is available on Windows only".to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn object_descriptor_has_the_expected_offsets() {
        let bytes = object_descriptor(96.0, 35.0);
        assert!(bytes.len() > 52);
        assert_eq!(&bytes[44..48], &(52u32).to_le_bytes());
        let user_units = user_type_len();
        assert_eq!(
            &bytes[48..52],
            &((52 + user_units * 2) as u32).to_le_bytes()
        );
    }

    fn user_type_len() -> usize {
        wide(USER_TYPE).len()
    }

    #[test]
    fn utf16_text_is_nul_terminated() {
        let bytes = utf16_bytes("x^2");
        assert_eq!(bytes.len(), 8);
        assert_eq!(&bytes[6..8], &[0, 0]);
    }
}
