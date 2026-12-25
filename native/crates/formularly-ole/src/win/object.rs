//! The embedded equation object: `IOleObject`, `IDataObject`, `IPersistStorage`
//! and `IViewObject2` over one equation document.
//!
//! Word and PowerPoint keep a cached picture and data of every embedded
//! object. They listen for changes through `IDataObject::DAdvise` (one
//! connection per format), through `IViewObject::SetAdvise` for the view and
//! through `IOleObject::Advise` for the object's lifetime; they draw the
//! picture through `IViewObject::Draw` and ask `IPersistStorage::IsDirty`
//! whether the object has changes that still have to be saved. All four paths
//! are implemented here, so an edit made through the editor reaches the
//! container's data, picture and change flag.

use crate::advise::{
    AdviseFormat, NotificationPlan, ADVF_ONLYONCE, ADVF_PRIMEFIRST,
};
use crate::document::preview_extent_pt;
use crate::protocol::{
    potential_format_table, pt_to_himetric, verb_action, VerbAction, ClipboardFormats,
    DVASPECT_CONTENT, DVASPECT_THUMBNAIL, VERBS,
};
use crate::session::{EditOutcome, EditRequest};
use crate::streams;
use crate::win::com::{co_task_string, wide_to_string};
use crate::win::data_object::{self, SnapshotDataObject};
use crate::win::enums::{StatDataEntry, StatDataEnumerator, VerbEnumerator};
use crate::win::notify::{self, SendMedium};
use crate::win::storage;
use crate::win::view;
use crate::win::ServerShared;
use core::ffi::c_void;
use std::collections::{BTreeMap, BTreeSet};
use std::sync::{Arc, Mutex, MutexGuard};
use windows::core::{implement, Error, GUID, Result, HRESULT, PCWSTR, PWSTR};
use windows::Win32::Foundation::{
    BOOL, DV_E_DVASPECT, DV_E_FORMATETC, DV_E_LINDEX, DV_E_TYMED, E_FAIL, E_INVALIDARG, E_NOTIMPL,
    E_POINTER, OLE_E_INVALIDRECT, OLE_E_NOCONNECTION, RECTL, S_FALSE, S_OK, SIZE,
};
use windows::Win32::Graphics::Gdi::{HDC, LOGPALETTE};
use windows::Win32::System::Com::StructuredStorage::{
    IPersistStorage, IPersistStorage_Impl, IStorage,
};
use windows::Win32::System::Com::{
    DVASPECT, DVTARGETDEVICE, FORMATETC, IAdviseSink, IDataObject, IDataObject_Impl,
    IEnumFORMATETC, IEnumSTATDATA, IPersist_Impl, STGMEDIUM,
};
use windows::Win32::System::Ole::{
    IOleClientSite, IOleObject, IOleObject_Impl, IViewObject_Impl, IViewObject2,
    IViewObject2_Impl, OLECLOSE, OLECLOSE_NOSAVE, OLEGETMONIKER, OLEMISC,
    OLEMISC_CANTLINKINSIDE, OLEMISC_RENDERINGISDEVICEINDEPENDENT, OLEMISC_SETCLIENTSITEFIRST,
    OLEWHICHMK, USERCLASSTYPE, USERCLASSTYPE_APPNAME,
};

/// One `IDataObject::DAdvise` connection: the format the container asked
/// about, its flags and the sink to notify.
#[derive(Clone)]
pub struct DataAdviseConnection {
    pub formatetc: AdviseFormat,
    pub advf: u32,
    pub sink: IAdviseSink,
}

/// The single `IViewObject::SetAdvise` connection.
#[derive(Clone)]
pub struct ViewAdviseConnection {
    pub aspects: u32,
    pub advf: u32,
    pub sink: IAdviseSink,
}

/// Mutable state of one embedded equation.
pub struct ObjectState {
    pub document: crate::document::EquationDocument,
    pub dirty: bool,
    /// Advances on every change of the equation so a save that races with an
    /// edit does not clear the dirty flag of the newer change.
    pub generation: u64,
    pub client_site: Option<IOleClientSite>,
    pub host_names: Option<(String, String)>,
    pub storage: Option<IStorage>,
    pub extra: BTreeMap<String, Vec<u8>>,
    pub extent_himetric: Option<(i32, i32)>,
    /// Connections made through `IOleObject::Advise` (object lifetime).
    pub ole_advise: BTreeMap<u32, IAdviseSink>,
    /// Connections made through `IDataObject::DAdvise` (data changes).
    pub data_advise: BTreeMap<u32, DataAdviseConnection>,
    /// Connection made through `IViewObject::SetAdvise` (view changes).
    pub view_advise: Option<ViewAdviseConnection>,
    pub next_advise: u32,
    pub freeze_tokens: BTreeSet<u32>,
    pub next_freeze: u32,
    /// True between `IPersistStorage::Save` and `SaveCompleted`: the storage
    /// belongs to the container and must not be written from here.
    pub no_scribble: bool,
    /// True while the editor is open for this object.
    pub editing: bool,
}

impl ObjectState {
    fn new() -> Self {
        Self {
            document: crate::document::EquationDocument::blank("display"),
            dirty: false,
            generation: 0,
            client_site: None,
            host_names: None,
            storage: None,
            extra: BTreeMap::new(),
            extent_himetric: None,
            ole_advise: BTreeMap::new(),
            data_advise: BTreeMap::new(),
            view_advise: None,
            next_advise: 2,
            freeze_tokens: BTreeSet::new(),
            next_freeze: 1,
            no_scribble: false,
            editing: false,
        }
    }
}

/// The COM object handed to Word or PowerPoint.
#[implement(IOleObject, IDataObject, IPersistStorage, IViewObject2)]
pub struct FormularlyObject {
    pub shared: Arc<ServerShared>,
    pub state: Arc<Mutex<ObjectState>>,
}

thread_local! {
    /// Every object created on the apartment thread, so the server can close
    /// editing sessions when it stops.
    static LIVE_OBJECTS: std::cell::RefCell<Vec<std::sync::Weak<Mutex<ObjectState>>>> =
        std::cell::RefCell::new(Vec::new());
}

fn register_object(state: &Arc<Mutex<ObjectState>>) {
    LIVE_OBJECTS.with(|objects| {
        let mut list = objects.borrow_mut();
        list.retain(|weak| weak.strong_count() > 0);
        list.push(Arc::downgrade(state));
    });
}

/// Tell every object that still exists on the apartment thread that editing
/// ended (used when the server stops).
pub fn close_all_objects() {
    let states: Vec<Arc<Mutex<ObjectState>>> = LIVE_OBJECTS.with(|objects| {
        objects.borrow().iter().filter_map(std::sync::Weak::upgrade).collect()
    });
    for state in states {
        end_editing(&state);
        let sinks: Vec<IAdviseSink> =
            lock_state(&state).ole_advise.values().cloned().collect();
        for sink in &sinks {
            notify::on_close(sink);
        }
    }
}

/// Handle to an object's state that may travel through a worker thread.
///
/// The state is only ever locked on the server's apartment thread; the worker
/// thread just carries the handle until the job runs there.
#[derive(Clone)]
struct StateToken(Arc<Mutex<ObjectState>>);

// Safety: the wrapped state is never read or written on the worker thread.
unsafe impl Send for StateToken {}

impl StateToken {
    fn state(&self) -> &Arc<Mutex<ObjectState>> {
        &self.0
    }
}

impl FormularlyObject {
    pub fn new(shared: Arc<ServerShared>) -> Self {
        let state = Arc::new(Mutex::new(ObjectState::new()));
        register_object(&state);
        Self { shared, state }
    }

    fn lock(&self) -> MutexGuard<'_, ObjectState> {
        lock_state(&self.state)
    }

    fn extent(&self, state: &ObjectState) -> (i32, i32) {
        if let Some((cx, cy)) = state.extent_himetric {
            return (cx, cy);
        }
        if let (Some(width), Some(height)) = (state.document.width_pt(), state.document.height_pt()) {
            if width > 0.0 && height > 0.0 {
                return (pt_to_himetric(width), pt_to_himetric(height));
            }
        }
        if let Some(bytes) = state.document.preview() {
            if let Some((width, height)) = preview_extent_pt(bytes) {
                if width > 0.0 && height > 0.0 {
                    return (pt_to_himetric(width), pt_to_himetric(height));
                }
            }
        }
        (pt_to_himetric(96.0), pt_to_himetric(35.0))
    }

    /// Write the current equation into the container's storage.
    fn save_to(&self, target: &IStorage, commit: bool) -> Result<()> {
        let (document, extra) = {
            let mut state = self.lock();
            state.document.sync_preview_metadata();
            (state.document.clone(), state.extra.clone())
        };
        let set = streams::write_object_with_extras(&document, &extra);
        unsafe { storage::write_snapshot(target, &set, commit) }
    }

    fn show_window(&self, show: bool) {
        show_window_for(&self.state, show);
    }
}

fn lock_state(state: &Mutex<ObjectState>) -> MutexGuard<'_, ObjectState> {
    state.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
}

fn next_cookie(state: &mut ObjectState) -> u32 {
    let cookie = state.next_advise.max(1);
    state.next_advise = state.next_advise.wrapping_add(1).max(1);
    cookie
}

fn show_window_for(state: &Mutex<ObjectState>, show: bool) {
    let site = lock_state(state).client_site.clone();
    if let Some(site) = site {
        unsafe {
            let _ = site.OnShowWindow(BOOL(if show { 1 } else { 0 }));
        }
    }
}

/// End the editing session: hide the object and allow a second double-click
/// to open the editor again.
///
/// The advise connections stay in place: the container keeps them for the
/// lifetime of the object and will call the matching `Unadvise` itself. They
/// must not be dropped just because one editing session ended.
fn end_editing(state: &Mutex<ObjectState>) {
    show_window_for(state, false);
    let mut st = lock_state(state);
    st.editing = false;
}

/// Write the current equation into the container's storage when it has one.
fn write_host_storage(state: &Mutex<ObjectState>, commit: bool) -> bool {
    let (document, extra, target) = {
        let mut st = lock_state(state);
        if st.no_scribble {
            return false;
        }
        st.document.sync_preview_metadata();
        (st.document.clone(), st.extra.clone(), st.storage.clone())
    };
    let Some(target) = target else {
        return false;
    };
    let set = streams::write_object_with_extras(&document, &extra);
    unsafe { storage::write_snapshot(&target, &set, commit) }.is_ok()
}

/// Ask the container to save the object; falls back to the stored storage.
fn save_object(state: &Mutex<ObjectState>) -> bool {
    let (dirty, site) = {
        let st = lock_state(state);
        (st.dirty, st.client_site.clone())
    };
    if !dirty {
        return true;
    }
    let mut saved = false;
    if let Some(site) = site {
        saved = unsafe { site.SaveObject() }.is_ok();
    }
    if !saved {
        saved = write_host_storage(state, true);
    }
    if saved {
        lock_state(state).dirty = false;
    }
    saved
}

fn to_formatetc(format: AdviseFormat) -> FORMATETC {
    FORMATETC {
        cfFormat: format.cf,
        ptd: std::ptr::null_mut(),
        dwAspect: format.aspect,
        lindex: format.lindex,
        tymed: format.tymed,
    }
}

fn format_query_error(error: crate::protocol::FormatQueryError) -> Error {
    Error::from(match error {
        crate::protocol::FormatQueryError::Format => DV_E_FORMATETC,
        crate::protocol::FormatQueryError::Aspect => DV_E_DVASPECT,
        crate::protocol::FormatQueryError::Index => DV_E_LINDEX,
        crate::protocol::FormatQueryError::Tymed => DV_E_TYMED,
    })
}

/// The format and medium one data-change notification carries.
fn data_change_medium(
    document: &crate::document::EquationDocument,
    formats: &ClipboardFormats,
    plan: &NotificationPlan,
) -> (AdviseFormat, SendMedium) {
    if plan.spec.is_none() || plan.nodata || plan.formatetc.cf == 0 {
        return (plan.formatetc, SendMedium::none());
    }
    let request = to_formatetc(plan.formatetc);
    let medium = match unsafe { data_object::get_data(document, formats, &request) } {
        Ok(medium) => SendMedium::from_stgmedium(medium),
        Err(_) => SendMedium::none(),
    };
    (plan.formatetc, medium)
}

/// Tell every advise sink that the object changed.
///
/// The calls are queued to the notification worker, so the object's apartment
/// stays free while the container processes them. The picture is pushed in
/// the format each `IDataObject::DAdvise` connection registered for, and a
/// connection without `ADVF_NODATA` receives the data itself: a bare format
/// name leaves a container's cache unable to draw the new picture.
fn notify_changed(shared: &ServerShared, state: &Mutex<ObjectState>) {
    let (document, formats, ole_sinks, data_connections, view_connection) = {
        let st = lock_state(state);
        (
            st.document.clone(),
            shared.formats,
            st.ole_advise.values().cloned().collect::<Vec<_>>(),
            st.data_advise
                .iter()
                .map(|(cookie, connection)| {
                    (*cookie, connection.formatetc, connection.advf, connection.sink.clone())
                })
                .collect::<Vec<_>>(),
            st.view_advise
                .as_ref()
                .map(|connection| (connection.aspects, connection.advf, connection.sink.clone())),
        )
    };
    let potential = potential_format_table(&formats);
    let mut expired: Vec<u32> = Vec::new();
    for (cookie, format, advf, sink) in &data_connections {
        notify::on_save(sink);
        notify::on_view_change(sink, DVASPECT_CONTENT);
        if let Ok(plan) = format.plan(*advf, &potential) {
            let (formatetc, medium) = data_change_medium(&document, &formats, &plan);
            notify::on_data_change(sink, formatetc, medium);
            if plan.only_once {
                expired.push(*cookie);
            }
        }
    }
    if !expired.is_empty() {
        let removed: Vec<_> = {
            let mut st = lock_state(state);
            expired.iter().filter_map(|cookie| st.data_advise.remove(cookie)).collect()
        };
        outside_lock(removed);
    }
    for sink in &ole_sinks {
        notify::on_save(sink);
        notify::on_view_change(sink, DVASPECT_CONTENT);
    }
    if let Some((aspects, advf, sink)) = view_connection {
        notify::on_view_change(&sink, single_aspect(aspects));
        if advf & ADVF_ONLYONCE != 0 {
            let removed = lock_state(state).view_advise.take();
            outside_lock(removed);
        }
    }
}

/// Release COM pointers taken out of the object state after the state lock
/// has been given up.
///
/// Releasing a container's interface (its client site, advise sink or
/// storage) is a call into the container. While that call is in progress COM
/// delivers the container's own calls into this apartment thread — `Draw`,
/// `GetExtent`, `GetData` — and every one of them takes the state lock. The
/// lock is not re-entrant, so a release made while holding it blocks the
/// apartment for good, and the container, waiting for its call, stops
/// responding to the user. Old pointers are therefore always taken out under
/// the lock and dropped here, afterwards.
fn outside_lock<T>(value: T) {
    drop(value);
}

fn single_aspect(aspects: u32) -> u32 {
    if aspects & DVASPECT_CONTENT != 0 {
        DVASPECT_CONTENT
    } else if aspects & DVASPECT_THUMBNAIL != 0 {
        DVASPECT_THUMBNAIL
    } else {
        DVASPECT_CONTENT
    }
}

/// Queue the change notifications for the next turn of the apartment loop.
///
/// Used by entry points the container calls into: calling the container's
/// advise sink synchronously from inside such a call can deadlock a
/// single-threaded container (or fail with an outgoing-call error).
fn post_notifications(shared: &Arc<ServerShared>, state: &Arc<Mutex<ObjectState>>) {
    let shared_for_job = shared.clone();
    let token = StateToken(state.clone());
    shared.post(move || {
        notify_changed(&shared_for_job, token.state());
    });
}

/// Apply one update sent while the editor stays open: the document shows the
/// new equation at once and the object stays in its editing state.
fn apply_live_update(shared: &Arc<ServerShared>, state: &Arc<Mutex<ObjectState>>, outcome: EditOutcome) {
    let EditOutcome::Updated { payload, preview, preview_wmf } = outcome else {
        return;
    };
    let applied = {
        let mut st = lock_state(state);
        let result = st.document.apply_update(payload, preview);
        if result.is_ok() {
            if preview_wmf.is_some() {
                st.document.set_wmf_preview(preview_wmf);
            }
            st.dirty = true;
            st.generation = st.generation.wrapping_add(1);
            st.extent_himetric = None;
        }
        result
    };
    match applied {
        Ok(()) => {
            let _ = write_host_storage(state, true);
            notify_changed(shared, state);
        }
        Err(error) => eprintln!("formularly: updated equation: {error}"),
    }
}

fn apply_outcome(shared: &Arc<ServerShared>, state: &Arc<Mutex<ObjectState>>, outcome: EditOutcome) {
    match outcome {
        EditOutcome::Updated { payload, preview, preview_wmf } => {
            let applied = {
                let mut st = lock_state(state);
                let result = st.document.apply_update(payload, preview);
                if result.is_ok() {
                    if preview_wmf.is_some() {
                        st.document.set_wmf_preview(preview_wmf);
                    }
                    st.dirty = true;
                    st.generation = st.generation.wrapping_add(1);
                    // Report the edited equation's own geometry again.
                    st.extent_himetric = None;
                }
                result
            };
            match applied {
                Ok(()) => {
                    // Put the new streams into the container's storage so the
                    // container's next save stores the edit. The object stays
                    // dirty until that save happens; asking the container to
                    // save from here would re-enter a container that may be
                    // saving its document already.
                    let _ = write_host_storage(state, true);
                    end_editing(state);
                    notify_changed(shared, state);
                }
                Err(error) => {
                    eprintln!("formularly: updated equation: {error}");
                    end_editing(state);
                }
            }
        }
        EditOutcome::Unchanged | EditOutcome::Cancelled => end_editing(state),
        EditOutcome::Failed(message) => {
            eprintln!("formularly: equation editor: {message}");
            end_editing(state);
        }
    }
}

impl Drop for FormularlyObject {
    fn drop(&mut self) {
        self.shared.object_released();
    }
}

fn as_windows_error(message: impl std::fmt::Display) -> Error {
    eprintln!("formularly: {message}");
    Error::from(E_FAIL)
}

fn aspect_ok(aspect: DVASPECT) -> bool {
    aspect.0 == DVASPECT_CONTENT || aspect.0 == DVASPECT_THUMBNAIL
}

impl IOleObject_Impl for FormularlyObject_Impl {
    fn SetClientSite(&self, pclientsite: Option<&IOleClientSite>) -> Result<()> {
        // Release the previous site only after the state lock is free: see
        // `outside_lock`.
        let previous = std::mem::replace(&mut self.lock().client_site, pclientsite.cloned());
        outside_lock(previous);
        Ok(())
    }

    fn GetClientSite(&self) -> Result<IOleClientSite> {
        self.lock()
            .client_site
            .clone()
            .ok_or_else(|| Error::from(E_FAIL))
    }

    fn SetHostNames(
        &self,
        szcontainerapp: &PCWSTR,
        szcontainerobj: &PCWSTR,
    ) -> Result<()> {
        let app = unsafe { wide_to_string(*szcontainerapp) };
        let obj = unsafe { wide_to_string(*szcontainerobj) };
        self.lock().host_names = Some((app, obj));
        Ok(())
    }

    fn Close(&self, dwsaveoption: &OLECLOSE) -> Result<()> {
        if dwsaveoption.0 != OLECLOSE_NOSAVE.0 {
            let _ = save_object(&self.state);
        }
        let sinks: Vec<IAdviseSink> = self.lock().ole_advise.values().cloned().collect();
        for sink in &sinks {
            notify::on_save(sink);
            notify::on_close(sink);
        }
        end_editing(&self.state);
        Ok(())
    }

    fn SetMoniker(
        &self,
        _dwwhichmoniker: &OLEWHICHMK,
        _pmk: Option<&windows::Win32::System::Com::IMoniker>,
    ) -> Result<()> {
        Err(E_NOTIMPL.into())
    }

    fn GetMoniker(
        &self,
        _dwassign: &OLEGETMONIKER,
        _dwwhichmoniker: &OLEWHICHMK,
    ) -> Result<windows::Win32::System::Com::IMoniker> {
        Err(E_NOTIMPL.into())
    }

    fn InitFromData(
        &self,
        pdataobject: Option<&IDataObject>,
        _fcreation: BOOL,
        _dwreserved: u32,
    ) -> Result<()> {
        let Some(data) = pdataobject else {
            return Err(E_POINTER.into());
        };
        let ids = self.shared.formats;
        let formatetc = FORMATETC {
            cfFormat: ids.equation_data,
            ptd: std::ptr::null_mut(),
            dwAspect: DVASPECT_CONTENT,
            lindex: -1,
            tymed: crate::protocol::TYMED_HGLOBAL,
        };
        let medium = unsafe { data.GetData(&formatetc)? };
        let result = {
            let mut state = self.lock();
            let outcome = unsafe { data_object::set_data(&mut state.document, &ids, &formatetc, &medium) };
            if outcome.result.is_ok() {
                state.dirty = true;
                state.generation = state.generation.wrapping_add(1);
                state.extent_himetric = None;
            }
            outcome.result
        };
        // `GetData` handed this medium to us; it is released here, after the
        // lock, because its release may call into the container that gave it.
        let mut medium = medium;
        unsafe { windows::Win32::System::Ole::ReleaseStgMedium(&mut medium) };
        match result {
            Ok(()) => {
                post_notifications(&self.shared, &self.state);
                Ok(())
            }
            Err(error) => Err(as_windows_error(format!("InitFromData: {}", describe_set_data(&error)))),
        }
    }

    fn GetClipboardData(&self, _dwreserved: u32) -> Result<IDataObject> {
        let document = self.lock().document.clone();
        let snapshot = SnapshotDataObject::new(document, self.shared.formats);
        Ok(snapshot.into())
    }

    fn DoVerb(
        &self,
        iverb: i32,
        _lpmsg: *const windows::Win32::UI::WindowsAndMessaging::MSG,
        _pactivesite: Option<&IOleClientSite>,
        _lindex: i32,
        _hwndparent: windows::Win32::Foundation::HWND,
        _lprcposrect: *const windows::Win32::Foundation::RECT,
    ) -> Result<()> {
        match verb_action(iverb) {
            VerbAction::Unsupported => Err(E_NOTIMPL.into()),
            VerbAction::Hide => {
                self.show_window(false);
                Ok(())
            }
            VerbAction::OpenEditor => {
                let (document, host_names, editing) = {
                    let state = self.lock();
                    (state.document.clone(), state.host_names.clone(), state.editing)
                };
                // A second double-click while the editor is already open just
                // brings it forward instead of starting another session.
                if editing {
                    self.show_window(true);
                    return Ok(());
                }
                let mode = self.shared.resolve_open_mode();
                let mut request = EditRequest::from_document(&document, mode);
                if let Some((app, obj)) = host_names {
                    if !app.is_empty() {
                        request.container_app = Some(app);
                    }
                    if !obj.is_empty() {
                        request.container_obj = Some(obj);
                    }
                }
                self.lock().editing = true;
                self.show_window(true);
                // DoVerb returns at once: the editor runs on a worker thread
                // and the result is applied on the apartment thread through
                // the server's job queue, so Word and PowerPoint are never
                // blocked waiting for the user to finish editing.
                let shared = self.shared.clone();
                let token = StateToken(self.state.clone());
                std::thread::spawn(move || {
                    let mut pump = || {};
                    // Every Update the user sends while the editor stays open is
                    // applied to the document at once; editing ends only when
                    // the editor closes.
                    let live_shared = shared.clone();
                    let live_token = token.clone();
                    let mut on_update = |update: EditOutcome| {
                        let shared_for_job = live_shared.clone();
                        let token_for_job = live_token.clone();
                        live_shared.post(move || {
                            apply_live_update(&shared_for_job, token_for_job.state(), update);
                        });
                    };
                    let outcome = shared.config.editor.open_live(&request, &mut pump, &mut on_update);
                    let shared_for_job = shared.clone();
                    let token_for_job = token.clone();
                    shared.post(move || {
                        apply_outcome(&shared_for_job, token_for_job.state(), outcome);
                    });
                });
                Ok(())
            }
        }
    }

    fn EnumVerbs(&self) -> Result<windows::Win32::System::Ole::IEnumOLEVERB> {
        Ok(VerbEnumerator::new(VERBS.to_vec()).into())
    }

    fn Update(&self) -> Result<()> {
        // A container calls Update to refresh its caches; queue the change
        // notifications so this call returns without re-entering the caller.
        post_notifications(&self.shared, &self.state);
        Ok(())
    }

    fn IsUpToDate(&self) -> Result<()> {
        Ok(())
    }

    fn GetUserClassID(&self) -> Result<GUID> {
        Ok(crate::win::com::CLSID_GUID)
    }

    fn GetUserType(&self, dwformoftype: &USERCLASSTYPE) -> Result<PWSTR> {
        let text = if dwformoftype.0 == USERCLASSTYPE_APPNAME.0 {
            "Formularly"
        } else {
            crate::protocol::USER_TYPE
        };
        Ok(unsafe { co_task_string(text) })
    }

    fn SetExtent(&self, dwdrawaspect: DVASPECT, psizel: *const SIZE) -> Result<()> {
        if !aspect_ok(dwdrawaspect) {
            return Err(DV_E_DVASPECT.into());
        }
        if psizel.is_null() {
            return Err(E_POINTER.into());
        }
        let size = unsafe { *psizel };
        if size.cx <= 0 || size.cy <= 0 {
            return Err(E_INVALIDARG.into());
        }
        self.lock().extent_himetric = Some((size.cx, size.cy));
        Ok(())
    }

    fn GetExtent(&self, dwdrawaspect: DVASPECT) -> Result<SIZE> {
        if !aspect_ok(dwdrawaspect) {
            return Err(DV_E_DVASPECT.into());
        }
        let state = self.lock();
        let (cx, cy) = self.extent(&state);
        Ok(SIZE { cx, cy })
    }

    fn Advise(&self, padvsink: Option<&IAdviseSink>) -> Result<u32> {
        let Some(sink) = padvsink else {
            return Err(E_POINTER.into());
        };
        let mut state = self.lock();
        let cookie = next_cookie(&mut state);
        state.ole_advise.insert(cookie, sink.clone());
        Ok(cookie)
    }

    fn Unadvise(&self, dwconnection: u32) -> Result<()> {
        let removed = self.lock().ole_advise.remove(&dwconnection);
        match removed {
            Some(sink) => {
                outside_lock(sink);
                Ok(())
            }
            None => Err(OLE_E_NOCONNECTION.into()),
        }
    }

    fn EnumAdvise(&self) -> Result<IEnumSTATDATA> {
        let state = self.lock();
        let entries = state
            .ole_advise
            .iter()
            .map(|(cookie, sink)| StatDataEntry {
                formatetc: FORMATETC {
                    cfFormat: 0,
                    ptd: std::ptr::null_mut(),
                    dwAspect: DVASPECT_CONTENT,
                    lindex: -1,
                    tymed: 0,
                },
                advf: 0,
                sink: sink.clone(),
                cookie: *cookie,
            })
            .collect();
        Ok(StatDataEnumerator::new(entries).into())
    }

    fn GetMiscStatus(&self, dwaspect: DVASPECT) -> Result<OLEMISC> {
        if aspect_ok(dwaspect) {
            Ok(OLEMISC(
                OLEMISC_RENDERINGISDEVICEINDEPENDENT.0
                    | OLEMISC_SETCLIENTSITEFIRST.0
                    | OLEMISC_CANTLINKINSIDE.0,
            ))
        } else {
            Ok(OLEMISC(0))
        }
    }

    fn SetColorScheme(&self, _plogpal: *const LOGPALETTE) -> Result<()> {
        Err(E_NOTIMPL.into())
    }
}

impl IDataObject_Impl for FormularlyObject_Impl {
    fn GetData(&self, pformatetcin: *const FORMATETC) -> Result<STGMEDIUM> {
        let state = self.lock();
        unsafe { data_object::get_data(&state.document, &self.shared.formats, pformatetcin) }
    }

    fn GetDataHere(&self, pformatetc: *const FORMATETC, pmedium: *mut STGMEDIUM) -> Result<()> {
        let state = self.lock();
        unsafe {
            data_object::get_data_here(&state.document, &self.shared.formats, pformatetc, pmedium)
        }
    }

    fn QueryGetData(&self, pformatetc: *const FORMATETC) -> HRESULT {
        let state = self.lock();
        unsafe { data_object::query_get_data(&state.document, &self.shared.formats, pformatetc) }
    }

    fn GetCanonicalFormatEtc(
        &self,
        pformatectin: *const FORMATETC,
        pformatetcout: *mut FORMATETC,
    ) -> HRESULT {
        unsafe { data_object::get_canonical_format_etc(pformatectin, pformatetcout) }
    }

    fn SetData(
        &self,
        pformatetc: *const FORMATETC,
        pmedium: *const STGMEDIUM,
        frelease: BOOL,
    ) -> Result<()> {
        let outcome = {
            let mut state = self.lock();
            let outcome = unsafe {
                data_object::set_data(&mut state.document, &self.shared.formats, pformatetc, pmedium)
            };
            if outcome.result.is_ok() {
                state.dirty = true;
                state.generation = state.generation.wrapping_add(1);
                state.extent_himetric = None;
            }
            outcome
        };
        // The lock is released: releasing the medium may call into the
        // container (see `outside_lock`).
        unsafe { data_object::release_medium(pmedium, outcome.owns_medium, frelease) };
        match outcome.result {
            Ok(()) => {
                post_notifications(&self.shared, &self.state);
                Ok(())
            }
            Err(error) => {
                let message = describe_set_data(&error);
                Err(as_windows_error(format!("SetData: {message}")))
            }
        }
    }

    fn EnumFormatEtc(&self, dwdirection: u32) -> Result<IEnumFORMATETC> {
        let state = self.lock();
        data_object::enum_format_etc(&state.document, &self.shared.formats, dwdirection)
    }

    fn DAdvise(
        &self,
        pformatetc: *const FORMATETC,
        advf: u32,
        padvsink: Option<&IAdviseSink>,
    ) -> Result<u32> {
        let Some(sink) = padvsink else {
            return Err(E_POINTER.into());
        };
        if pformatetc.is_null() {
            return Err(E_POINTER.into());
        }
        let request = unsafe { *pformatetc };
        let format = AdviseFormat::new(
            request.cfFormat,
            !request.ptd.is_null(),
            request.dwAspect,
            request.lindex,
            request.tymed,
        );
        let potential = potential_format_table(&self.shared.formats);
        if let Err(error) = format.resolve(&potential) {
            return Err(format_query_error(error));
        }
        let cookie = {
            let mut state = self.lock();
            let cookie = next_cookie(&mut state);
            state.data_advise.insert(
                cookie,
                DataAdviseConnection { formatetc: format, advf, sink: sink.clone() },
            );
            cookie
        };
        if advf & ADVF_PRIMEFIRST != 0 {
            let document = self.lock().document.clone();
            if let Ok(plan) = format.plan(advf, &potential) {
                let (formatetc, medium) =
                    data_change_medium(&document, &self.shared.formats, &plan);
                notify::on_data_change(sink, formatetc, medium);
            }
            if advf & ADVF_ONLYONCE != 0 {
                let removed = self.lock().data_advise.remove(&cookie);
                outside_lock(removed);
            }
        }
        Ok(cookie)
    }

    fn DUnadvise(&self, dwconnection: u32) -> Result<()> {
        let removed = self.lock().data_advise.remove(&dwconnection);
        match removed {
            Some(connection) => {
                outside_lock(connection);
                Ok(())
            }
            None => Err(OLE_E_NOCONNECTION.into()),
        }
    }

    fn EnumDAdvise(&self) -> Result<IEnumSTATDATA> {
        let state = self.lock();
        let entries = state
            .data_advise
            .iter()
            .map(|(cookie, connection)| StatDataEntry {
                formatetc: to_formatetc(connection.formatetc),
                advf: connection.advf,
                sink: connection.sink.clone(),
                cookie: *cookie,
            })
            .collect();
        Ok(StatDataEnumerator::new(entries).into())
    }
}

impl IViewObject_Impl for FormularlyObject_Impl {
    fn Draw(
        &self,
        dwdrawaspect: DVASPECT,
        lindex: i32,
        _pvaspect: *mut c_void,
        _ptd: *const DVTARGETDEVICE,
        _hdctargetdev: HDC,
        hdcdraw: HDC,
        lprcbounds: *const RECTL,
        lprcwbounds: *const RECTL,
        _pfncontinue: isize,
        _dwcontinue: usize,
    ) -> Result<()> {
        if !aspect_ok(dwdrawaspect) {
            return Err(DV_E_DVASPECT.into());
        }
        if lindex != -1 {
            return Err(DV_E_LINDEX.into());
        }
        if hdcdraw.0.is_null() || lprcbounds.is_null() {
            return Err(E_INVALIDARG.into());
        }
        let bounds = unsafe { *lprcbounds };
        if bounds.right <= bounds.left || bounds.bottom <= bounds.top {
            return Err(OLE_E_INVALIDRECT.into());
        }
        let wbounds = if lprcwbounds.is_null() {
            None
        } else {
            Some(unsafe { *lprcwbounds })
        };
        let document = self.lock().document.clone();
        view::draw_document(&document, hdcdraw, &bounds, wbounds.as_ref())
    }

    fn GetColorSet(
        &self,
        _dwdrawaspect: DVASPECT,
        _lindex: i32,
        _pvaspect: *mut c_void,
        _ptd: *const DVTARGETDEVICE,
        _hictargetdev: HDC,
        ppcolorset: *mut *mut LOGPALETTE,
    ) -> Result<()> {
        if !ppcolorset.is_null() {
            unsafe {
                *ppcolorset = std::ptr::null_mut();
            }
        }
        Err(E_NOTIMPL.into())
    }

    fn Freeze(
        &self,
        dwdrawaspect: DVASPECT,
        lindex: i32,
        _pvaspect: *mut c_void,
        pdwfreeze: *mut u32,
    ) -> Result<()> {
        if !aspect_ok(dwdrawaspect) {
            return Err(DV_E_DVASPECT.into());
        }
        if lindex != -1 {
            return Err(DV_E_LINDEX.into());
        }
        if pdwfreeze.is_null() {
            return Err(E_POINTER.into());
        }
        let mut state = self.lock();
        let token = state.next_freeze.max(1);
        state.next_freeze = state.next_freeze.wrapping_add(1).max(1);
        state.freeze_tokens.insert(token);
        unsafe {
            *pdwfreeze = token;
        }
        Ok(())
    }

    fn Unfreeze(&self, dwfreeze: u32) -> Result<()> {
        let mut state = self.lock();
        if state.freeze_tokens.remove(&dwfreeze) {
            Ok(())
        } else {
            Err(E_INVALIDARG.into())
        }
    }

    fn SetAdvise(
        &self,
        aspects: DVASPECT,
        advf: u32,
        padvsink: Option<&IAdviseSink>,
    ) -> Result<()> {
        let bits = aspects.0 as u32;
        let stored_aspects = if bits == 0 { DVASPECT_CONTENT } else { bits };
        let previous = std::mem::replace(
            &mut self.lock().view_advise,
            padvsink.map(|sink| ViewAdviseConnection {
                aspects: stored_aspects,
                advf,
                sink: sink.clone(),
            }),
        );
        outside_lock(previous);
        if let Some(sink) = padvsink {
            if advf & ADVF_PRIMEFIRST != 0 {
                notify::on_view_change(sink, single_aspect(stored_aspects));
                if advf & ADVF_ONLYONCE != 0 {
                    let removed = self.lock().view_advise.take();
                    outside_lock(removed);
                }
            }
        }
        Ok(())
    }

    fn GetAdvise(
        &self,
        paspects: *mut u32,
        padvf: *mut u32,
        ppadvsink: *mut Option<IAdviseSink>,
    ) -> Result<()> {
        let (aspects, advf, sink) = {
            let state = self.lock();
            match &state.view_advise {
                Some(connection) => (
                    connection.aspects,
                    connection.advf,
                    Some(connection.sink.clone()),
                ),
                None => (0, 0, None),
            }
        };
        unsafe {
            if !paspects.is_null() {
                *paspects = aspects;
            }
            if !padvf.is_null() {
                *padvf = advf;
            }
            if !ppadvsink.is_null() {
                *ppadvsink = sink;
            }
        }
        Ok(())
    }
}

impl IViewObject2_Impl for FormularlyObject_Impl {
    fn GetExtent(
        &self,
        dwdrawaspect: DVASPECT,
        lindex: i32,
        _ptd: *const DVTARGETDEVICE,
    ) -> Result<SIZE> {
        if !aspect_ok(dwdrawaspect) {
            return Err(DV_E_DVASPECT.into());
        }
        if lindex != -1 {
            return Err(DV_E_LINDEX.into());
        }
        let state = self.lock();
        let (cx, cy) = self.extent(&state);
        Ok(SIZE { cx, cy })
    }
}

impl IPersist_Impl for FormularlyObject_Impl {
    fn GetClassID(&self) -> Result<GUID> {
        Ok(crate::win::com::CLSID_GUID)
    }
}

impl IPersistStorage_Impl for FormularlyObject_Impl {
    fn IsDirty(&self) -> HRESULT {
        if self.lock().dirty {
            S_OK
        } else {
            S_FALSE
        }
    }

    fn InitNew(&self, pstg: Option<&IStorage>) -> Result<()> {
        let storage = pstg.ok_or_else(|| Error::from(E_POINTER))?;
        let document = crate::document::EquationDocument::blank("display");
        let set = streams::write_object(&document);
        unsafe { storage::write_snapshot(storage, &set, true)? };
        let previous = {
            let mut state = self.lock();
            state.document = document;
            state.extra.clear();
            state.dirty = false;
            state.no_scribble = false;
            state.extent_himetric = None;
            state.storage.replace(storage.clone())
        };
        outside_lock(previous);
        Ok(())
    }

    fn Load(&self, pstg: Option<&IStorage>) -> Result<()> {
        let storage = pstg.ok_or_else(|| Error::from(E_POINTER))?;
        let set = unsafe { storage::read_snapshot(storage)? };
        // An empty storage is a fresh embedded object: start from a blank
        // equation. A storage that holds other streams but no equation stream
        // is damaged and reported.
        let (document, extra) = if set.is_empty() {
            (crate::document::EquationDocument::blank("display"), BTreeMap::new())
        } else {
            match streams::read_object(&set, true) {
                Ok(object) => (object.document, object.extra),
                // A picture whose bytes no longer match the recorded digest is
                // still loadable: the next save records the current picture.
                Err(streams::StreamError::PreviewMismatch { .. }) => {
                    eprintln!(
                        "formularly: the stored preview picture does not match render.preview_sha256; the current picture is kept"
                    );
                    let object = streams::read_object(&set, false).map_err(|error| {
                        as_windows_error(format!("loading equation object: {error}"))
                    })?;
                    (object.document, object.extra)
                }
                Err(error) => {
                    return Err(as_windows_error(format!("loading equation object: {error}")))
                }
            }
        };
        let previous = {
            let mut state = self.lock();
            state.document = document;
            state.extra = extra;
            state.dirty = false;
            state.no_scribble = false;
            state.extent_himetric = None;
            state.storage.replace(storage.clone())
        };
        outside_lock(previous);
        Ok(())
    }

    fn Save(&self, pstgsave: Option<&IStorage>, _fsameasload: BOOL) -> Result<()> {
        let target = match pstgsave {
            Some(storage) => storage.clone(),
            None => self
                .lock()
                .storage
                .clone()
                .ok_or_else(|| Error::from(E_FAIL))?,
        };
        let generation = self.lock().generation;
        // The storage belongs to the container during Save: write the streams
        // without committing it, and let the container commit after
        // SaveCompleted returns.
        self.save_to(&target, false)?;
        let previous = {
            let mut state = self.lock();
            state.no_scribble = true;
            if state.generation == generation {
                state.dirty = false;
            }
            state.storage.replace(target)
        };
        outside_lock(previous);
        Ok(())
    }

    fn SaveCompleted(&self, pstgnew: Option<&IStorage>) -> Result<()> {
        let previous = {
            let mut state = self.lock();
            state.no_scribble = false;
            // `Save` already cleared the dirty flag for the generation it
            // wrote. A change that arrived after that save has set the flag
            // again and must stay dirty until the container saves it too.
            match pstgnew {
                Some(storage) => state.storage.replace(storage.clone()),
                None => None,
            }
        };
        outside_lock(previous);
        Ok(())
    }

    fn HandsOffStorage(&self) -> Result<()> {
        let previous = {
            let mut state = self.lock();
            state.no_scribble = false;
            state.storage.take()
        };
        outside_lock(previous);
        Ok(())
    }
}

fn describe_set_data(error: &data_object::SetDataError) -> String {
    match error {
        data_object::SetDataError::UnsupportedFormat => "unsupported format".to_string(),
        data_object::SetDataError::UnsupportedTymed => "unsupported storage medium".to_string(),
        data_object::SetDataError::BadData(message) => message.clone(),
        data_object::SetDataError::Document(error) => error.to_string(),
    }
}
