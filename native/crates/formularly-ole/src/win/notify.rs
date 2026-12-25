//! Delivery of OLE advisory notifications from a worker thread.
//!
//! A container's advise sink lives in the container's apartment. Calling it
//! from the server's apartment thread would block that thread until the
//! container answers, and a container that is itself waiting for a call into
//! the object would then wait for ever. The sinks are therefore marshalled
//! into a stream and called on a thread of their own; the object's apartment
//! stays free to answer the container while the container processes the news.
//!
//! A notification medium built on the object's apartment (global memory,
//! `METAFILEPICT` or an enhanced-metafile handle) belongs to the process, not
//! to an apartment, so it travels with the notice and is released here after
//! the call. The container's side releases only the copy COM unmarshals for
//! it.

use std::sync::mpsc::{sync_channel, SyncSender, TrySendError};
use std::sync::LazyLock;

use windows::core::{IUnknown, Interface};
use windows::Win32::Foundation::HGLOBAL;
use windows::Win32::System::Com::Marshal::CoMarshalInterThreadInterfaceInStream;
use windows::Win32::System::Com::StructuredStorage::CoGetInterfaceAndReleaseStream;
use windows::Win32::System::Com::{
    CoInitializeEx, IAdviseSink, IStream, COINIT_MULTITHREADED, FORMATETC, STGMEDIUM, STGMEDIUM_0,
};
use windows::Win32::System::Ole::ReleaseStgMedium;

use crate::advise::AdviseFormat;

/// How many notifications may wait for the container before new ones are
/// dropped.
const QUEUE: usize = 64;

/// A storage medium owned by this process and safe to hand to another thread.
///
/// Only the three process-wide medium kinds the object produces are wrapped:
/// global memory, a `METAFILEPICT` in global memory and an enhanced-metafile
/// handle. None of them carries an apartment-bound interface pointer.
pub struct SendMedium(pub Option<STGMEDIUM>);

// SAFETY: global memory and metafile handles belong to the process, not to an
// apartment; the release interface is always null for the media built here.
unsafe impl Send for SendMedium {}

impl SendMedium {
    /// An empty `TYMED_NULL` medium.
    pub fn none() -> Self {
        SendMedium(Some(STGMEDIUM {
            tymed: 0,
            u: STGMEDIUM_0 { hGlobal: HGLOBAL(core::ptr::null_mut()) },
            pUnkForRelease: std::mem::ManuallyDrop::new(None),
        }))
    }

    /// Take ownership of a medium returned by `IDataObject::GetData`.
    ///
    /// The media built by the object have no `pUnkForRelease`; if one ever
    /// did, it would be released on the calling thread and an empty medium
    /// returned instead.
    pub fn from_stgmedium(mut medium: STGMEDIUM) -> Self {
        if !medium.pUnkForRelease.is_none() {
            unsafe { ReleaseStgMedium(&mut medium) };
            return Self::none();
        }
        Self(Some(medium))
    }
}

impl Drop for SendMedium {
    fn drop(&mut self) {
        if let Some(mut medium) = self.0.take() {
            if medium.tymed != 0 {
                unsafe { ReleaseStgMedium(&mut medium) };
            }
        }
    }
}

/// A marshalled interface on its way to the worker thread.
struct Marshalled(IStream);

// SAFETY: the stream is the value COM hands out for moving an interface
// between apartments; the worker unmarshals it in its own apartment before
// making any call on it.
unsafe impl Send for Marshalled {}

enum Notice {
    OnSave(Marshalled),
    OnViewChange(Marshalled, u32),
    OnDataChange(Marshalled, AdviseFormat, SendMedium),
    OnClose(Marshalled),
}

static TO_HOST: LazyLock<SyncSender<Notice>> = LazyLock::new(|| {
    let (sender, receiver) = sync_channel::<Notice>(QUEUE);
    std::thread::Builder::new()
        .name("formularly-ole-notify".to_string())
        .spawn(move || {
            let _ = unsafe { CoInitializeEx(None, COINIT_MULTITHREADED).ok() };
            for notice in receiver {
                deliver(notice);
            }
        })
        .ok();
    sender
});

/// Tell an advise sink that the object was saved.
pub fn on_save(sink: &IAdviseSink) {
    send(marshal::<IAdviseSink>(sink).map(Notice::OnSave));
}

/// Tell an advise sink that the object's view changed.
pub fn on_view_change(sink: &IAdviseSink, aspects: u32) {
    send(marshal::<IAdviseSink>(sink).map(|stream| Notice::OnViewChange(stream, aspects)));
}

/// Tell an advise sink that the object's data changed, carrying the new
/// value in the format the connection registered for (or an empty medium).
pub fn on_data_change(sink: &IAdviseSink, format: AdviseFormat, medium: SendMedium) {
    send(
        marshal::<IAdviseSink>(sink).map(|stream| Notice::OnDataChange(stream, format, medium)),
    );
}

/// Tell an advise sink that the object returned to the loaded state.
pub fn on_close(sink: &IAdviseSink) {
    send(marshal::<IAdviseSink>(sink).map(Notice::OnClose));
}

fn send(notice: Option<Notice>) {
    let Some(notice) = notice else {
        return;
    };
    match TO_HOST.try_send(notice) {
        Ok(()) => {}
        Err(TrySendError::Full(_)) => {
            eprintln!("formularly: the container is not answering; a notification was dropped");
        }
        Err(TrySendError::Disconnected(_)) => {}
    }
}

fn marshal<T: Interface>(interface: &T) -> Option<Marshalled> {
    let unknown: IUnknown = match interface.cast() {
        Ok(unknown) => unknown,
        Err(_) => return None,
    };
    match unsafe { CoMarshalInterThreadInterfaceInStream(&T::IID, &unknown) } {
        Ok(stream) => Some(Marshalled(stream)),
        Err(_) => None,
    }
}

fn unmarshal<T: Interface>(stream: Marshalled) -> Option<T> {
    match unsafe { CoGetInterfaceAndReleaseStream::<_, T>(&stream.0) } {
        Ok(interface) => Some(interface),
        Err(_) => None,
    }
}

fn deliver(notice: Notice) {
    match notice {
        Notice::OnSave(stream) => {
            if let Some(sink) = unmarshal::<IAdviseSink>(stream) {
                unsafe { sink.OnSave() };
            }
        }
        Notice::OnViewChange(stream, aspects) => {
            if let Some(sink) = unmarshal::<IAdviseSink>(stream) {
                unsafe { sink.OnViewChange(aspects, -1) };
            }
        }
        Notice::OnDataChange(stream, format, mut medium) => {
            if let Some(sink) = unmarshal::<IAdviseSink>(stream) {
                let formatetc = FORMATETC {
                    cfFormat: format.cf,
                    ptd: std::ptr::null_mut(),
                    dwAspect: format.aspect,
                    lindex: format.lindex,
                    tymed: format.tymed,
                };
                if let Some(mut stg) = medium.0.take() {
                    unsafe { sink.OnDataChange(&formatetc, &stg) };
                    if stg.tymed != 0 {
                        unsafe { ReleaseStgMedium(&mut stg) };
                    }
                }
            }
        }
        Notice::OnClose(stream) => {
            if let Some(sink) = unmarshal::<IAdviseSink>(stream) {
                unsafe { sink.OnClose() };
            }
        }
    }
}
