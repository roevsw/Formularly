//! The out-of-process OLE local server: COM initialization, class object
//! registration for `/Embedding`, and the message loop.

use crate::protocol::{ClipboardFormats, OpenMode};
use crate::session::read_open_mode;
use crate::win::com::{self, CLSID_GUID};
use crate::win::factory::ClassFactory;
use crate::win::ServerConfig;
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Instant;
use windows::core::Result;
use windows::Win32::System::Com::{
    CoInitializeEx, CoRegisterClassObject, CoResumeClassObjects, CoRevokeClassObject, CoUninitialize,
    IClassFactory, CLSCTX_LOCAL_SERVER, COINIT_APARTMENTTHREADED, COINIT_DISABLE_OLE1DDE,
    REGCLS_MULTIPLEUSE, REGCLS_SUSPENDED,
};
use windows::Win32::System::Threading::GetCurrentThreadId;
use windows::Win32::UI::WindowsAndMessaging::{
    DispatchMessageW, GetMessageW, KillTimer, PostQuitMessage, PostThreadMessageW, SetTimer,
    TranslateMessage, MSG, WM_APP, WM_TIMER,
};

/// Posted to the server thread when a job is waiting in `pending`.
pub const WAKE_MESSAGE: u32 = WM_APP + 0x51;

/// State shared by the class factory and every object the server creates.
pub struct ServerShared {
    pub config: ServerConfig,
    pub formats: ClipboardFormats,
    live_objects: AtomicUsize,
    ever_created: AtomicBool,
    locks: AtomicUsize,
    started: Instant,
    /// Thread that owns the COM apartment and runs the message loop.
    thread_id: AtomicU32,
    /// Jobs that must run on the apartment thread (edit results, notifications).
    pending: Mutex<Vec<Box<dyn FnOnce() + Send + 'static>>>,
}

impl ServerShared {
    pub fn new(config: ServerConfig) -> Self {
        Self {
            config,
            formats: com::register_clipboard_formats(),
            live_objects: AtomicUsize::new(0),
            ever_created: AtomicBool::new(false),
            locks: AtomicUsize::new(0),
            started: Instant::now(),
            thread_id: AtomicU32::new(0),
            pending: Mutex::new(Vec::new()),
        }
    }

    /// Queue a job for the apartment thread and wake the message loop.
    pub fn post(&self, job: impl FnOnce() + Send + 'static) {
        let mut pending = self.pending.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        pending.push(Box::new(job));
        drop(pending);
        let thread = self.thread_id.load(Ordering::SeqCst);
        if thread != 0 {
            unsafe {
                let _ = PostThreadMessageW(
                    thread,
                    WAKE_MESSAGE,
                    windows::Win32::Foundation::WPARAM(0),
                    windows::Win32::Foundation::LPARAM(0),
                );
            }
        }
    }

    /// Run every queued job on the apartment thread.
    pub fn run_pending(&self) {
        loop {
            let job = {
                let mut pending = self.pending.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
                pending.pop()
            };
            match job {
                Some(job) => job(),
                None => break,
            }
        }
    }

    /// Tell every object that still exists that editing ended.
    pub fn close_all_objects(&self) {
        crate::win::object::close_all_objects();
    }

    /// Called by the class factory before an object is handed out.
    pub fn object_created(&self) {
        self.ever_created.store(true, Ordering::SeqCst);
        self.live_objects.fetch_add(1, Ordering::SeqCst);
    }

    /// Called when the last interface pointer to an object is released.
    pub fn object_released(&self) {
        let _ = self
            .live_objects
            .fetch_update(Ordering::SeqCst, Ordering::SeqCst, |value| {
                Some(value.saturating_sub(1))
            });
    }

    pub fn lock_server(&self, lock: bool) {
        if lock {
            self.locks.fetch_add(1, Ordering::SeqCst);
        } else {
            let _ = self
                .locks
                .fetch_update(Ordering::SeqCst, Ordering::SeqCst, |value| {
                    Some(value.saturating_sub(1))
                });
        }
    }

    /// The user's opening mode: explicit configuration first, then the
    /// settings file, then the panel.
    pub fn resolve_open_mode(&self) -> OpenMode {
        if let Some(mode) = self.config.open_mode {
            return mode;
        }
        let path = self
            .config
            .settings_path
            .clone()
            .or_else(crate::session::settings_path);
        read_open_mode(path.as_deref())
    }

    fn should_quit(&self) -> bool {
        let live = self.live_objects.load(Ordering::SeqCst);
        let locks = self.locks.load(Ordering::SeqCst);
        let created = self.ever_created.load(Ordering::SeqCst);
        if self.config.quit_when_idle && created && live == 0 && locks == 0 {
            return true;
        }
        if !created && self.started.elapsed() >= self.config.activation_timeout {
            return true;
        }
        false
    }
}

/// Run the COM local server on the current thread until the containers are
/// done with the class. Returns the process exit code.
pub fn run_server(config: ServerConfig) -> i32 {
    unsafe {
        let hr = CoInitializeEx(None, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE);
        if let Err(error) = hr.ok() {
            eprintln!("formularly: COM initialisation failed (0x{:08X})", error.code().0);
            return 1;
        }
        let shared = Arc::new(ServerShared::new(config));
        shared.thread_id.store(GetCurrentThreadId(), Ordering::SeqCst);
        let code = match register_and_pump(&shared) {
            Ok(code) => code,
            Err(error) => {
                eprintln!("formularly: OLE server error (0x{:08X})", error.code().0);
                1
            }
        };
        CoUninitialize();
        code
    }
}

unsafe fn register_and_pump(shared: &Arc<ServerShared>) -> Result<i32> {
    let factory: IClassFactory = ClassFactory::new(shared.clone()).into();
    let cookie = CoRegisterClassObject(
        &CLSID_GUID,
        &factory,
        CLSCTX_LOCAL_SERVER,
        REGCLS_MULTIPLEUSE | REGCLS_SUSPENDED,
    )?;
    let _ = CoResumeClassObjects();
    let timer = SetTimer(None, 0, 200, None);
    let mut message = MSG::default();
    loop {
        let result = GetMessageW(&mut message, None, 0, 0);
        if result.0 <= 0 {
            break;
        }
        if message.message == WAKE_MESSAGE {
            shared.run_pending();
            if shared.should_quit() {
                PostQuitMessage(0);
            }
            continue;
        }
        if message.message == WM_TIMER {
            shared.run_pending();
            if shared.should_quit() {
                PostQuitMessage(0);
            }
            continue;
        }
        let _ = TranslateMessage(&message);
        DispatchMessageW(&message);
        shared.run_pending();
        if shared.should_quit() {
            PostQuitMessage(0);
        }
    }
    if timer != 0 {
        let _ = KillTimer(None, timer);
    }
    // Editing ends the same way when the server stops.
    shared.close_all_objects();
    // A session still open now can no longer deliver its result: remove its
    // folder so nothing stays behind and its helper process ends as well.
    let _ = crate::session::cleanup_own_sessions();
    let _ = CoRevokeClassObject(cookie);
    Ok(0)
}
