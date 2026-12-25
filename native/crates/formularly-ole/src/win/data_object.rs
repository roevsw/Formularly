//! `IDataObject` support: clipboard formats, global memory and metafile
//! handles for the object and for read-only snapshots handed to the container.

use crate::document::{preview_extent_pt, EquationDocument};
use crate::protocol::{
    check_format, encode_cp1252, format_table_with_wmf, pt_to_himetric, ClipboardFormats,
    Flavor, FormatQueryError, FormatSpec, PreviewKind, TYMED_ENHMF, TYMED_HGLOBAL, TYMED_MFPICT,
};
use crate::win::com::{alloc_hglobal, alloc_hglobal_value, global_from_bytes};
use crate::win::enums::FormatEnumerator;
use core::ffi::c_void;
use std::mem::ManuallyDrop;
use windows::core::{implement, Error, Result, HRESULT};
use windows::Win32::Foundation::{
    BOOL, DATA_S_SAMEFORMATETC, DV_E_DVASPECT, DV_E_FORMATETC, DV_E_LINDEX, DV_E_TYMED, E_FAIL,
    E_NOTIMPL, E_POINTER, OLE_E_ADVISENOTSUPPORTED, S_OK,
};
use windows::Win32::Graphics::Gdi::{
    DeleteMetaFile, GetEnhMetaFileBits, GetMetaFileBitsEx, SetEnhMetaFileBits, SetMetaFileBitsEx,
    HENHMETAFILE, MM_ANISOTROPIC,
};
use windows::Win32::System::Com::{
    IAdviseSink, IDataObject, IDataObject_Impl, IEnumFORMATETC, IEnumSTATDATA, FORMATETC, STGMEDIUM,
    STGMEDIUM_0,
};
use windows::Win32::System::DataExchange::METAFILEPICT;
use windows::Win32::System::Ole::ReleaseStgMedium;

fn query_error(error: FormatQueryError) -> HRESULT {
    match error {
        FormatQueryError::Format => DV_E_FORMATETC,
        FormatQueryError::Aspect => DV_E_DVASPECT,
        FormatQueryError::Index => DV_E_LINDEX,
        FormatQueryError::Tymed => DV_E_TYMED,
    }
}

/// Formats offered for a document.
///
/// When the preview is a metafile (or a Windows metafile rendering is stored
/// beside it), the classic `CF_METAFILEPICT` presentation is offered as well
/// as the newer formats; containers that cache the classic picture register
/// for it through `IDataObject::DAdvise`.
pub fn formats_for(document: &EquationDocument, ids: &ClipboardFormats) -> Vec<FormatSpec> {
    let preview = document
        .preview()
        .map(|_| document.preview_kind().unwrap_or(PreviewKind::Unknown));
    let wmf_available = document.wmf_preview().is_some()
        || matches!(preview, Some(PreviewKind::Wmf) | Some(PreviewKind::Emf));
    format_table_with_wmf(preview, wmf_available, ids)
}

fn hglobal_medium(bytes: &[u8]) -> Result<STGMEDIUM> {
    let handle = global_from_bytes(bytes)?;
    Ok(STGMEDIUM {
        tymed: TYMED_HGLOBAL,
        u: STGMEDIUM_0 { hGlobal: handle },
        pUnkForRelease: ManuallyDrop::new(None),
    })
}

fn utf16_nul(text: &str) -> Vec<u8> {
    let mut out = Vec::with_capacity(text.len() * 2 + 2);
    for unit in text.encode_utf16() {
        out.extend_from_slice(&unit.to_le_bytes());
    }
    out.extend_from_slice(&0u16.to_le_bytes());
    out
}

fn ansi_nul(text: &str) -> Vec<u8> {
    let mut out = encode_cp1252(text);
    out.push(0);
    out
}

/// Strip the 22-byte placeable header from a WMF, returning standard
/// metafile bits (what `SetMetaFileBitsEx` expects).
pub fn standard_wmf_bytes(data: &[u8]) -> &[u8] {
    if data.len() > 22 && data[0..4] == [0xD7, 0xCD, 0xC6, 0x9A] {
        &data[22..]
    } else {
        data
    }
}

fn metafile_pict_medium(document: &EquationDocument, wmf: &[u8]) -> Result<STGMEDIUM> {
    let bits = standard_wmf_bytes(wmf);
    if bits.is_empty() {
        return Err(E_FAIL.into());
    }
    let handle = unsafe { SetMetaFileBitsEx(bits) };
    if handle.0.is_null() {
        return Err(E_FAIL.into());
    }
    let (width_pt, height_pt) = match (document.width_pt(), document.height_pt()) {
        (Some(width), Some(height)) if width > 0.0 && height > 0.0 => (width, height),
        _ => preview_extent_pt(wmf).unwrap_or((1.0, 1.0)),
    };
    let pict = METAFILEPICT {
        mm: MM_ANISOTROPIC.0,
        xExt: pt_to_himetric(width_pt),
        yExt: pt_to_himetric(height_pt),
        hMF: handle,
    };
    let block = unsafe { alloc_hglobal_value(&pict) };
    match block {
        Ok(hglobal) => Ok(STGMEDIUM {
            tymed: TYMED_MFPICT,
            u: STGMEDIUM_0 { hMetaFilePict: hglobal.0 },
            pUnkForRelease: ManuallyDrop::new(None),
        }),
        Err(error) => {
            unsafe {
                let _ = DeleteMetaFile(handle);
            }
            Err(error)
        }
    }
}

fn enh_metafile_medium(emf: &[u8]) -> Result<STGMEDIUM> {
    let handle = unsafe { SetEnhMetaFileBits(emf) };
    if handle.0.is_null() {
        return Err(E_FAIL.into());
    }
    Ok(STGMEDIUM {
        tymed: TYMED_ENHMF,
        u: STGMEDIUM_0 { hEnhMetaFile: handle },
        pUnkForRelease: ManuallyDrop::new(None),
    })
}

fn build_medium(document: &EquationDocument, spec: FormatSpec) -> Result<STGMEDIUM> {
    match spec.flavor {
        Flavor::EquationJson | Flavor::EquationJsonAlias => hglobal_medium(&document.canonical_bytes()),
        Flavor::Latex => hglobal_medium(document.latex_text().as_bytes()),
        Flavor::UnicodeText => hglobal_medium(&utf16_nul(&document.latex_text())),
        Flavor::AnsiText => hglobal_medium(&ansi_nul(&document.latex_text())),
        Flavor::PreviewPicture | Flavor::Png | Flavor::Svg => {
            let bytes = document.preview().ok_or_else(|| Error::from(E_FAIL))?;
            hglobal_medium(bytes)
        }
        Flavor::MetafilePict => {
            let bytes = crate::win::view::wmf_bytes_for_document(document)
                .ok_or_else(|| Error::from(E_FAIL))?;
            metafile_pict_medium(document, &bytes)
        }
        Flavor::EnhMetafile => {
            let bytes = document.preview().ok_or_else(|| Error::from(E_FAIL))?;
            enh_metafile_medium(bytes)
        }
    }
}

/// `IDataObject::GetData`.
///
/// # Safety
/// `pformatetcin` must be null or point to a valid `FORMATETC`.
pub unsafe fn get_data(
    document: &EquationDocument,
    ids: &ClipboardFormats,
    pformatetcin: *const FORMATETC,
) -> Result<STGMEDIUM> {
    if pformatetcin.is_null() {
        return Err(E_POINTER.into());
    }
    let request = &*pformatetcin;
    let specs = formats_for(document, ids);
    let spec = check_format(
        &specs,
        request.cfFormat,
        request.dwAspect,
        request.lindex,
        request.tymed,
    )
    .map_err(query_error)?;
    build_medium(document, spec)
}

/// `IDataObject::GetDataHere` for global-memory formats.
///
/// # Safety
/// `pformatetc` and `pmedium` must be valid pointers.
pub unsafe fn get_data_here(
    document: &EquationDocument,
    ids: &ClipboardFormats,
    pformatetc: *const FORMATETC,
    pmedium: *mut STGMEDIUM,
) -> Result<()> {
    if pformatetc.is_null() || pmedium.is_null() {
        return Err(E_POINTER.into());
    }
    let request = &*pformatetc;
    let specs = formats_for(document, ids);
    let spec = check_format(
        &specs,
        request.cfFormat,
        request.dwAspect,
        request.lindex,
        request.tymed,
    )
    .map_err(query_error)?;
    let bytes: Vec<u8> = match spec.flavor {
        Flavor::EquationJson | Flavor::EquationJsonAlias => document.canonical_bytes(),
        Flavor::Latex => document.latex_text().into_bytes(),
        Flavor::UnicodeText => utf16_nul(&document.latex_text()),
        Flavor::AnsiText => ansi_nul(&document.latex_text()),
        Flavor::PreviewPicture | Flavor::Png | Flavor::Svg => {
            document.preview().map(|b| b.to_vec()).ok_or_else(|| Error::from(E_FAIL))?
        }
        // Metafile flavours are handles, not global memory; use GetData.
        Flavor::MetafilePict | Flavor::EnhMetafile => return Err(DV_E_TYMED.into()),
    };
    let handle = alloc_hglobal(&bytes)?;
    pmedium.write(STGMEDIUM {
        tymed: TYMED_HGLOBAL,
        u: STGMEDIUM_0 { hGlobal: handle },
        pUnkForRelease: ManuallyDrop::new(None),
    });
    Ok(())
}

/// `IDataObject::QueryGetData`.
///
/// # Safety
/// `pformatetc` must be null or point to a valid `FORMATETC`.
pub unsafe fn query_get_data(
    document: &EquationDocument,
    ids: &ClipboardFormats,
    pformatetc: *const FORMATETC,
) -> HRESULT {
    if pformatetc.is_null() {
        return E_POINTER;
    }
    let request = &*pformatetc;
    let specs = formats_for(document, ids);
    match check_format(
        &specs,
        request.cfFormat,
        request.dwAspect,
        request.lindex,
        request.tymed,
    ) {
        Ok(_) => S_OK,
        Err(error) => query_error(error),
    }
}

/// `IDataObject::GetCanonicalFormatEtc`.
///
/// # Safety
/// Both pointers must be valid or null.
pub unsafe fn get_canonical_format_etc(
    pformatetcin: *const FORMATETC,
    pformatetcout: *mut FORMATETC,
) -> HRESULT {
    if pformatetcin.is_null() || pformatetcout.is_null() {
        return E_POINTER;
    }
    let input = &*pformatetcin;
    let had_target = !input.ptd.is_null();
    let mut output = *input;
    output.ptd = std::ptr::null_mut();
    pformatetcout.write(output);
    if had_target {
        DATA_S_SAMEFORMATETC
    } else {
        S_OK
    }
}

/// `IDataObject::EnumFormatEtc`.
pub fn enum_format_etc(
    document: &EquationDocument,
    ids: &ClipboardFormats,
    _direction: u32,
) -> Result<IEnumFORMATETC> {
    let formats = formats_for(document, ids);
    Ok(FormatEnumerator::new(formats).into())
}

fn trim_trailing_zeros(bytes: &[u8]) -> &[u8] {
    let mut end = bytes.len();
    while end > 0 && bytes[end - 1] == 0 {
        end -= 1;
    }
    &bytes[..end]
}

fn decode_utf16(bytes: &[u8]) -> String {
    let end = if bytes.len() >= 2 && bytes[bytes.len() - 2..] == [0, 0] {
        bytes.len() - 2
    } else {
        bytes.len()
    };
    let units: Vec<u16> = bytes[..end]
        .chunks_exact(2)
        .map(|pair| u16::from_le_bytes([pair[0], pair[1]]))
        .collect();
    String::from_utf16(&units).unwrap_or_default()
}

unsafe fn read_global_bytes(handle: windows::Win32::Foundation::HGLOBAL) -> Option<Vec<u8>> {
    crate::win::com::copy_from_hglobal(handle)
}

unsafe fn metafile_bytes_from_pict(pointer: *mut c_void) -> Option<Vec<u8>> {
    if pointer.is_null() {
        return None;
    }
    let pict = &*(pointer as *const METAFILEPICT);
    let size = GetMetaFileBitsEx(pict.hMF, 0, None);
    if size == 0 {
        return None;
    }
    let mut buffer = vec![0u8; size as usize];
    let written = GetMetaFileBitsEx(pict.hMF, size, Some(buffer.as_mut_ptr() as *mut c_void));
    if written == 0 {
        return None;
    }
    buffer.truncate(written as usize);
    Some(buffer)
}

unsafe fn enhmetafile_bytes(handle: HENHMETAFILE) -> Option<Vec<u8>> {
    let size = GetEnhMetaFileBits(handle, None);
    if size == 0 {
        return None;
    }
    let mut buffer = vec![0u8; size as usize];
    let written = GetEnhMetaFileBits(handle, Some(&mut buffer));
    if written == 0 {
        return None;
    }
    buffer.truncate(written as usize);
    Some(buffer)
}

/// Why `SetData` could not accept a medium.
#[derive(Debug)]
pub enum SetDataError {
    UnsupportedFormat,
    UnsupportedTymed,
    BadData(String),
    Document(crate::document::DocumentError),
}

impl From<SetDataError> for Error {
    fn from(error: SetDataError) -> Self {
        match error {
            SetDataError::UnsupportedFormat => Error::from(DV_E_FORMATETC),
            SetDataError::UnsupportedTymed => Error::from(DV_E_TYMED),
            SetDataError::BadData(_) => Error::from(E_FAIL),
            SetDataError::Document(_) => Error::from(E_FAIL),
        }
    }
}

/// What `set_data` did with a pushed `STGMEDIUM`.
pub struct SetDataOutcome {
    pub result: std::result::Result<(), SetDataError>,
    /// The format was accepted, so a medium pushed with `fRelease` now belongs
    /// to this object and must be released with [`release_medium`].
    pub owns_medium: bool,
}

/// Apply a pushed `STGMEDIUM` to the document.
///
/// The medium is only read here, never released: releasing it can call into
/// the container (`pUnkForRelease`, or a stream or storage the container
/// owns), and the caller holds the object's state lock while this runs. The
/// caller releases the medium with [`release_medium`] after it has let go of
/// that lock.
///
/// # Safety
/// `pformatetc` and `pmedium` must be valid pointers.
pub unsafe fn set_data(
    document: &mut EquationDocument,
    ids: &ClipboardFormats,
    pformatetc: *const FORMATETC,
    pmedium: *const STGMEDIUM,
) -> SetDataOutcome {
    let refused = |error| SetDataOutcome { result: Err(error), owns_medium: false };
    if pformatetc.is_null() || pmedium.is_null() {
        return refused(SetDataError::BadData("null pointer".to_string()));
    }
    let request = &*pformatetc;
    let medium = &*pmedium;
    let specs = formats_for(document, ids);
    let spec = match check_format(
        &specs,
        request.cfFormat,
        request.dwAspect,
        request.lindex,
        request.tymed,
    ) {
        Ok(spec) => spec,
        Err(FormatQueryError::Tymed) => return refused(SetDataError::UnsupportedTymed),
        Err(_) => return refused(SetDataError::UnsupportedFormat),
    };
    SetDataOutcome { result: apply_medium(document, medium, spec.flavor), owns_medium: true }
}

/// Release a medium that [`set_data`] accepted, when it was pushed with
/// `fRelease`. Call this only while no state lock is held.
///
/// # Safety
/// `pmedium` must point to the medium given to [`set_data`].
pub unsafe fn release_medium(pmedium: *const STGMEDIUM, outcome_owns_medium: bool, frelease: BOOL) {
    if outcome_owns_medium && frelease.as_bool() && !pmedium.is_null() {
        ReleaseStgMedium(pmedium as *mut STGMEDIUM);
    }
}

unsafe fn apply_medium(
    document: &mut EquationDocument,
    medium: &STGMEDIUM,
    flavor: Flavor,
) -> std::result::Result<(), SetDataError> {
    let tymed = medium.tymed;
    let make_doc_error = SetDataError::Document;
    match flavor {
        Flavor::EquationJson | Flavor::EquationJsonAlias => {
            if tymed != TYMED_HGLOBAL {
                return Err(SetDataError::UnsupportedTymed);
            }
            let raw = read_global_bytes(medium.u.hGlobal)
                .ok_or_else(|| SetDataError::BadData("global memory is not readable".to_string()))?;
            let text = trim_trailing_zeros(&raw);
            let value: serde_json::Value = serde_json::from_slice(text)
                .map_err(|error| SetDataError::BadData(format!("not JSON: {error}")))?;
            if value.get("format").and_then(|f| f.as_str()) == Some(crate::protocol::FORMAT) {
                document.apply_update(value, None).map_err(make_doc_error)?;
            } else {
                let incoming = EquationDocument::from_external_json(value).map_err(make_doc_error)?;
                document
                    .apply_update(incoming.payload().clone(), None)
                    .map_err(make_doc_error)?;
            }
            document.clear_wmf_preview();
            Ok(())
        }
        Flavor::Latex => {
            if tymed != TYMED_HGLOBAL {
                return Err(SetDataError::UnsupportedTymed);
            }
            let raw = read_global_bytes(medium.u.hGlobal)
                .ok_or_else(|| SetDataError::BadData("global memory is not readable".to_string()))?;
            let text = String::from_utf8_lossy(trim_trailing_zeros(&raw)).to_string();
            document.set_pending_latex(&text);
            document.clear_wmf_preview();
            Ok(())
        }
        Flavor::UnicodeText => {
            if tymed != TYMED_HGLOBAL {
                return Err(SetDataError::UnsupportedTymed);
            }
            let raw = read_global_bytes(medium.u.hGlobal)
                .ok_or_else(|| SetDataError::BadData("global memory is not readable".to_string()))?;
            let text = decode_utf16(trim_trailing_zeros(&raw));
            document.set_pending_latex(&text);
            document.clear_wmf_preview();
            Ok(())
        }
        Flavor::AnsiText => {
            if tymed != TYMED_HGLOBAL {
                return Err(SetDataError::UnsupportedTymed);
            }
            let raw = read_global_bytes(medium.u.hGlobal)
                .ok_or_else(|| SetDataError::BadData("global memory is not readable".to_string()))?;
            let text = crate::protocol::decode_cp1252(trim_trailing_zeros(&raw));
            document.set_pending_latex(&text);
            document.clear_wmf_preview();
            Ok(())
        }
        Flavor::PreviewPicture | Flavor::Png | Flavor::Svg => {
            if tymed != TYMED_HGLOBAL {
                return Err(SetDataError::UnsupportedTymed);
            }
            let raw = read_global_bytes(medium.u.hGlobal)
                .ok_or_else(|| SetDataError::BadData("global memory is not readable".to_string()))?;
            // GlobalSize may include padding after the requested length;
            // no picture format ends in a zero byte, so trailing zeroes are
            // allocation slack rather than picture data.
            let picture = trim_trailing_zeros(&raw).to_vec();
            if picture.is_empty() {
                return Err(SetDataError::BadData("empty preview picture".to_string()));
            }
            document.set_preview(Some(picture));
            document.clear_wmf_preview();
            Ok(())
        }
        Flavor::MetafilePict => {
            if tymed != TYMED_MFPICT {
                return Err(SetDataError::UnsupportedTymed);
            }
            let bytes = metafile_bytes_from_pict(medium.u.hMetaFilePict)
                .ok_or_else(|| SetDataError::BadData("metafile could not be read".to_string()))?;
            document.set_wmf_preview(Some(bytes.clone()));
            document.set_preview(Some(bytes));
            Ok(())
        }
        Flavor::EnhMetafile => {
            if tymed != TYMED_ENHMF {
                return Err(SetDataError::UnsupportedTymed);
            }
            let bytes = enhmetafile_bytes(medium.u.hEnhMetaFile)
                .ok_or_else(|| SetDataError::BadData("enhanced metafile could not be read".to_string()))?;
            document.set_preview(Some(bytes));
            document.clear_wmf_preview();
            Ok(())
        }
    }
}

/// Read-only data object returned by `IOleObject::GetClipboardData` and used
/// for copy/paste.
#[implement(IDataObject)]
pub struct SnapshotDataObject {
    document: EquationDocument,
    formats: ClipboardFormats,
}

impl SnapshotDataObject {
    pub fn new(document: EquationDocument, formats: ClipboardFormats) -> Self {
        Self { document, formats }
    }
}

impl IDataObject_Impl for SnapshotDataObject_Impl {
    fn GetData(&self, pformatetcin: *const FORMATETC) -> Result<STGMEDIUM> {
        unsafe { get_data(&self.document, &self.formats, pformatetcin) }
    }

    fn GetDataHere(&self, pformatetc: *const FORMATETC, pmedium: *mut STGMEDIUM) -> Result<()> {
        unsafe { get_data_here(&self.document, &self.formats, pformatetc, pmedium) }
    }

    fn QueryGetData(&self, pformatetc: *const FORMATETC) -> HRESULT {
        unsafe { query_get_data(&self.document, &self.formats, pformatetc) }
    }

    fn GetCanonicalFormatEtc(
        &self,
        pformatectin: *const FORMATETC,
        pformatetcout: *mut FORMATETC,
    ) -> HRESULT {
        unsafe { get_canonical_format_etc(pformatectin, pformatetcout) }
    }

    fn SetData(
        &self,
        _pformatetc: *const FORMATETC,
        _pmedium: *const STGMEDIUM,
        _frelease: BOOL,
    ) -> Result<()> {
        Err(E_NOTIMPL.into())
    }

    fn EnumFormatEtc(&self, dwdirection: u32) -> Result<IEnumFORMATETC> {
        enum_format_etc(&self.document, &self.formats, dwdirection)
    }

    fn DAdvise(
        &self,
        _pformatetc: *const FORMATETC,
        _advf: u32,
        _padvsink: Option<&IAdviseSink>,
    ) -> Result<u32> {
        Err(OLE_E_ADVISENOTSUPPORTED.into())
    }

    fn DUnadvise(&self, _dwconnection: u32) -> Result<()> {
        Err(OLE_E_ADVISENOTSUPPORTED.into())
    }

    fn EnumDAdvise(&self) -> Result<IEnumSTATDATA> {
        Err(OLE_E_ADVISENOTSUPPORTED.into())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::protocol::{ClipboardFormats, PreviewKind};
    use serde_json::json;

    fn document_with(preview: Option<Vec<u8>>, render: serde_json::Value) -> EquationDocument {
        let payload = json!({
            "format": "formularly-equation",
            "format_version": 1,
            "id": "eq_TEST00000001",
            "rev": 1,
            "kind": "display",
            "ast": {"version": 1, "type": "math", "children": []},
            "latex": "x^2",
            "render": render,
        });
        EquationDocument::from_parts(payload, preview, false).unwrap()
    }

    #[test]
    fn placeable_wmf_header_is_stripped() {
        let mut wmf = vec![0xD7, 0xCD, 0xC6, 0x9A];
        wmf.extend_from_slice(&[0u8; 18]);
        wmf.extend_from_slice(&[1, 0, 9, 0]);
        let standard = standard_wmf_bytes(&wmf);
        assert_eq!(standard, &[1, 0, 9, 0]);
        // A standard metafile is returned unchanged.
        assert_eq!(standard_wmf_bytes(&[1, 0, 9, 0]), &[1, 0, 9, 0]);
    }

    #[test]
    fn text_encodings_are_nul_terminated() {
        assert_eq!(decode_utf16(&utf16_nul("a+b")), "a+b");
        assert_eq!(utf16_nul("a").len(), 4);
        assert_eq!(ansi_nul("x"), vec![b'x', 0]);
        assert_eq!(trim_trailing_zeros(b"abc\0\0"), b"abc");
        assert_eq!(trim_trailing_zeros(b""), b"");
    }

    #[test]
    fn formats_follow_the_preview_kind() {
        let ids = ClipboardFormats::sample();
        let wmf = vec![0xD7, 0xCD, 0xC6, 0x9A, 0, 0, 0, 0];
        assert_eq!(PreviewKind::sniff(&wmf), PreviewKind::Wmf);
        let doc = document_with(Some(wmf), json!({"width_pt": 96.0, "height_pt": 35.0}));
        let formats = formats_for(&doc, &ids);
        assert!(formats.iter().any(|f| f.flavor == Flavor::MetafilePict));
        assert!(formats.iter().any(|f| f.flavor == Flavor::EquationJson));
        assert!(formats.iter().any(|f| f.flavor == Flavor::UnicodeText));
        let plain = document_with(None, json!({"width_pt": 96.0, "height_pt": 35.0}));
        assert!(!formats_for(&plain, &ids)
            .iter()
            .any(|f| f.flavor == Flavor::MetafilePict));
    }
}
