//! Drawing the equation picture for `IViewObject::Draw` and producing the
//! classic Windows metafile presentation hosts cache as `CF_METAFILEPICT`.

use crate::document::{preview_extent_pt, EquationDocument};
use crate::protocol::{pt_to_himetric, PreviewKind};
use core::ffi::c_void;
use windows::core::{Error, PCWSTR, Result};
use windows::Win32::Foundation::{
    OLE_E_BLANK, OLE_E_INVALIDRECT, RECT, RECTL, VIEW_E_DRAW,
};
use windows::Win32::Graphics::Gdi::{
    CloseMetaFile, CreateMetaFileW, DeleteEnhMetaFile, DeleteMetaFile, GetMetaFileBitsEx, HDC,
    MM_ANISOTROPIC, PlayEnhMetaFile, PlayMetaFile, RestoreDC, SaveDC, SetEnhMetaFileBits,
    SetMapMode, SetMetaFileBitsEx, SetViewportExtEx, SetViewportOrgEx, SetWindowExtEx,
    SetWindowOrgEx,
};

/// Displayed size of the document picture in points, falling back to the
/// picture header and then to one point so a caller always gets a rectangle.
fn document_size_pt(document: &EquationDocument) -> (f64, f64) {
    if let (Some(width), Some(height)) = (document.width_pt(), document.height_pt()) {
        if width > 0.0 && height > 0.0 {
            return (width, height);
        }
    }
    if let Some(bytes) = document.preview() {
        if let Some((width, height)) = preview_extent_pt(bytes) {
            if width > 0.0 && height > 0.0 {
                return (width, height);
            }
        }
    }
    (1.0, 1.0)
}

/// The Windows metafile picture of a document: the stored WMF rendering,
/// a WMF preview, or a rendering recorded by playing the EMF preview.
pub fn wmf_bytes_for_document(document: &EquationDocument) -> Option<Vec<u8>> {
    if let Some(bytes) = document.wmf_preview() {
        if !bytes.is_empty() {
            return Some(bytes.to_vec());
        }
    }
    match document.preview_kind() {
        Some(PreviewKind::Wmf) => {
            document.preview().filter(|bytes| !bytes.is_empty()).map(|bytes| bytes.to_vec())
        }
        Some(PreviewKind::Emf) => {
            let emf = document.preview()?;
            let (width, height) = document_size_pt(document);
            emf_to_wmf(emf, width, height)
        }
        _ => None,
    }
}

/// Record an enhanced metafile into a Windows metafile by playing it on a
/// metafile device context.
///
/// The returned bytes are standard Windows metafile bits (the form
/// `SetMetaFileBitsEx` expects); the picture writer's own WMF is preferred
/// when it is available, so this conversion is only the fallback for an
/// object that stores an EMF preview alone.
pub fn emf_to_wmf(emf: &[u8], width_pt: f64, height_pt: f64) -> Option<Vec<u8>> {
    if emf.is_empty() {
        return None;
    }
    let width = pt_to_himetric(width_pt).max(1);
    let height = pt_to_himetric(height_pt).max(1);
    unsafe {
        let enhanced = SetEnhMetaFileBits(emf);
        if enhanced.0.is_null() {
            return None;
        }
        let dc = CreateMetaFileW(PCWSTR::null());
        if dc.0.is_null() {
            let _ = DeleteEnhMetaFile(enhanced);
            return None;
        }
        let _ = SetMapMode(dc, MM_ANISOTROPIC);
        let _ = SetWindowOrgEx(dc, 0, 0, None);
        let _ = SetWindowExtEx(dc, width, height, None);
        let _ = SetViewportOrgEx(dc, 0, 0, None);
        let _ = SetViewportExtEx(dc, width, height, None);
        let frame = RECT { left: 0, top: 0, right: width, bottom: height };
        let played = PlayEnhMetaFile(dc, enhanced, &frame);
        let metafile = CloseMetaFile(dc);
        let _ = DeleteEnhMetaFile(enhanced);
        if !played.as_bool() || metafile.0.is_null() {
            if !metafile.0.is_null() {
                let _ = DeleteMetaFile(metafile);
            }
            return None;
        }
        let size = GetMetaFileBitsEx(metafile, 0, None);
        if size == 0 {
            let _ = DeleteMetaFile(metafile);
            return None;
        }
        let mut buffer = vec![0u8; size as usize];
        let written = GetMetaFileBitsEx(
            metafile,
            size,
            Some(buffer.as_mut_ptr().cast::<c_void>()),
        );
        let _ = DeleteMetaFile(metafile);
        if written == 0 {
            return None;
        }
        buffer.truncate(written as usize);
        Some(buffer)
    }
}

/// Draw the document's picture into `bounds` on `hdc`.
pub fn draw_document(
    document: &EquationDocument,
    hdc: HDC,
    bounds: &RECTL,
    wbounds: Option<&RECTL>,
) -> Result<()> {
    if bounds.right <= bounds.left || bounds.bottom <= bounds.top {
        return Err(Error::from(OLE_E_INVALIDRECT));
    }
    match document.preview_kind() {
        Some(PreviewKind::Emf) => {
            let emf = document.preview().ok_or_else(|| Error::from(OLE_E_BLANK))?;
            if draw_emf(emf, hdc, bounds).is_ok() {
                return Ok(());
            }
            // Some device contexts refuse an enhanced metafile; the classic
            // rendering, when one is stored, still draws the same equation.
            if let Some(wmf) = document.wmf_preview() {
                return draw_wmf(wmf, document, hdc, bounds, wbounds);
            }
            Err(Error::from(VIEW_E_DRAW))
        }
        Some(PreviewKind::Wmf) => {
            let wmf = document.preview().ok_or_else(|| Error::from(OLE_E_BLANK))?;
            draw_wmf(wmf, document, hdc, bounds, wbounds)
        }
        _ => {
            if let Some(wmf) = document.wmf_preview() {
                draw_wmf(wmf, document, hdc, bounds, wbounds)
            } else {
                Err(Error::from(OLE_E_BLANK))
            }
        }
    }
}

fn draw_emf(emf: &[u8], hdc: HDC, bounds: &RECTL) -> Result<()> {
    unsafe {
        let enhanced = SetEnhMetaFileBits(emf);
        if enhanced.0.is_null() {
            return Err(Error::from(VIEW_E_DRAW));
        }
        let saved = SaveDC(hdc);
        let rect = RECT {
            left: bounds.left,
            top: bounds.top,
            right: bounds.right,
            bottom: bounds.bottom,
        };
        let played = PlayEnhMetaFile(hdc, enhanced, &rect);
        if saved != 0 {
            let _ = RestoreDC(hdc, saved);
        }
        let _ = DeleteEnhMetaFile(enhanced);
        if played.as_bool() {
            Ok(())
        } else {
            Err(Error::from(VIEW_E_DRAW))
        }
    }
}

fn draw_wmf(
    wmf: &[u8],
    document: &EquationDocument,
    hdc: HDC,
    bounds: &RECTL,
    wbounds: Option<&RECTL>,
) -> Result<()> {
    let bits = crate::win::data_object::standard_wmf_bytes(wmf);
    if bits.is_empty() {
        return Err(Error::from(OLE_E_BLANK));
    }
    let (width_pt, height_pt) = document_size_pt(document);
    let natural_width = pt_to_himetric(width_pt).max(1);
    let natural_height = pt_to_himetric(height_pt).max(1);
    let viewport_width = (bounds.right - bounds.left).max(1);
    let viewport_height = (bounds.bottom - bounds.top).max(1);
    unsafe {
        let metafile = SetMetaFileBitsEx(bits);
        if metafile.0.is_null() {
            return Err(Error::from(VIEW_E_DRAW));
        }
        let saved = SaveDC(hdc);
        if saved == 0 {
            let _ = DeleteMetaFile(metafile);
            return Err(Error::from(VIEW_E_DRAW));
        }
        // Map the metafile's window (its own natural extent, or the extent
        // of the metafile being recorded into) onto the requested bounds.
        let (window_left, window_top, window_width, window_height) = match wbounds {
            Some(outer) => (
                outer.left,
                outer.top,
                (outer.right - outer.left).max(1),
                (outer.bottom - outer.top).max(1),
            ),
            None => (0, 0, natural_width, natural_height),
        };
        let _ = SetMapMode(hdc, MM_ANISOTROPIC);
        let _ = SetWindowOrgEx(hdc, window_left, window_top, None);
        let _ = SetWindowExtEx(hdc, window_width, window_height, None);
        let _ = SetViewportOrgEx(hdc, bounds.left, bounds.top, None);
        let _ = SetViewportExtEx(hdc, viewport_width, viewport_height, None);
        let played = PlayMetaFile(hdc, metafile);
        let _ = RestoreDC(hdc, saved);
        let _ = DeleteMetaFile(metafile);
        if played.as_bool() {
            Ok(())
        } else {
            Err(Error::from(VIEW_E_DRAW))
        }
    }
}
