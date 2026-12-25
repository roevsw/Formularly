//! Reading and writing the equation streams through a COM `IStorage`.
//!
//! Word and PowerPoint hand the server an `IStorage` in
//! `IPersistStorage::Load` and expect the updated streams back through
//! `IPersistStorage::Save`. The helpers here translate between that storage
//! and the portable [`StreamSet`] snapshot.

use crate::protocol::{
    COMPOBJ_STREAM, EQUATION_STREAM, OBJINFO_STREAM, OLE_STREAM, PREVIEW_STREAM,
    PREVIEW_WMF_STREAM,
};
use crate::streams::StreamSet;
use crate::win::com::wide;
use windows::core::{PCWSTR, Result};
use windows::Win32::Foundation::STG_E_FILENOTFOUND;
use windows::Win32::System::Com::StructuredStorage::IStorage;
use windows::Win32::System::Com::{
    STGC_DEFAULT, STGM_CREATE, STGM_READ, STGM_READWRITE, STGM_SHARE_EXCLUSIVE,
};

/// The streams that make up an equation object.
pub const KNOWN_STREAMS: [&str; 6] = [
    COMPOBJ_STREAM,
    OLE_STREAM,
    OBJINFO_STREAM,
    EQUATION_STREAM,
    PREVIEW_STREAM,
    PREVIEW_WMF_STREAM,
];

/// Read a stream completely; `Ok(None)` when it does not exist.
///
/// # Safety
/// `storage` must be a valid COM storage pointer.
pub unsafe fn read_stream(storage: &IStorage, name: &str) -> Result<Option<Vec<u8>>> {
    let name_w = wide(name);
    let stream = match storage.OpenStream(
        PCWSTR(name_w.as_ptr()),
        None,
        STGM_READ | STGM_SHARE_EXCLUSIVE,
        0,
    ) {
        Ok(stream) => stream,
        Err(error) if error.code() == STG_E_FILENOTFOUND => return Ok(None),
        Err(error) => return Err(error),
    };
    read_stream_bytes(&stream).map(Some)
}

/// Read all bytes from an open stream.
///
/// # Safety
/// `stream` must be a valid COM stream pointer.
pub unsafe fn read_stream_bytes(stream: &windows::Win32::System::Com::IStream) -> Result<Vec<u8>> {
    let mut out = Vec::new();
    let mut chunk = [0u8; 16 * 1024];
    loop {
        let mut read = 0u32;
        let hr = stream.Read(chunk.as_mut_ptr() as *mut core::ffi::c_void, chunk.len() as u32, Some(&mut read));
        if hr.is_err() {
            return Err(hr.into());
        }
        if read == 0 {
            break;
        }
        out.extend_from_slice(&chunk[..read as usize]);
        if (read as usize) < chunk.len() {
            break;
        }
    }
    Ok(out)
}

/// Read every known stream from the storage into a snapshot.
///
/// # Safety
/// `storage` must be a valid COM storage pointer.
pub unsafe fn read_snapshot(storage: &IStorage) -> Result<StreamSet> {
    let mut set = StreamSet::new();
    for name in KNOWN_STREAMS {
        if let Some(bytes) = read_stream(storage, name)? {
            set.insert(name, bytes);
        }
    }
    Ok(set)
}

/// Write one stream, creating or replacing it, and commit it.
///
/// # Safety
/// `storage` must be a valid COM storage pointer.
pub unsafe fn write_stream(storage: &IStorage, name: &str, data: &[u8]) -> Result<()> {
    let name_w = wide(name);
    let stream = storage.CreateStream(
        PCWSTR(name_w.as_ptr()),
        STGM_CREATE | STGM_READWRITE | STGM_SHARE_EXCLUSIVE,
        0,
        0,
    )?;
    write_stream_bytes(&stream, data)?;
    stream.Commit(STGC_DEFAULT)?;
    Ok(())
}

/// Write all bytes to an open stream.
///
/// # Safety
/// `stream` must be a valid COM stream pointer.
pub unsafe fn write_stream_bytes(
    stream: &windows::Win32::System::Com::IStream,
    data: &[u8],
) -> Result<()> {
    let mut offset = 0usize;
    while offset < data.len() {
        let remaining = &data[offset..];
        let chunk = if remaining.len() > u32::MAX as usize {
            &remaining[..u32::MAX as usize]
        } else {
            remaining
        };
        let mut written = 0u32;
        let hr = stream.Write(chunk.as_ptr() as *const core::ffi::c_void, chunk.len() as u32, Some(&mut written));
        if hr.is_err() {
            return Err(hr.into());
        }
        if written == 0 {
            return Err(windows::Win32::Foundation::E_FAIL.into());
        }
        offset += written as usize;
    }
    Ok(())
}

/// Write a snapshot into the storage, optionally committing it.
///
/// Streams that are in the snapshot are written; a preview stream missing
/// from the snapshot is removed so a stale picture cannot survive an edit
/// that produced no picture.
///
/// `IPersistStorage::Save` must pass `commit = false`: the storage belongs to
/// the container during the call and the container commits it after
/// `SaveCompleted` returns. Every other caller writes outside a container
/// save and passes `commit = true` so the streams reach the compound file
/// immediately.
///
/// # Safety
/// `storage` must be a valid COM storage pointer.
pub unsafe fn write_snapshot(storage: &IStorage, set: &StreamSet, commit: bool) -> Result<()> {
    for name in KNOWN_STREAMS {
        match set.get(name) {
            Some(data) => write_stream(storage, name, data)?,
            None if name == PREVIEW_STREAM || name == PREVIEW_WMF_STREAM => {
                let name_w = wide(name);
                let _ = storage.DestroyElement(PCWSTR(name_w.as_ptr()));
            }
            None => {}
        }
    }
    if commit {
        storage.Commit(STGC_DEFAULT.0 as u32)?;
    }
    Ok(())
}
