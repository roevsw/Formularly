//! Enumerators for the object's verbs and data formats.

use crate::protocol::{FormatSpec, Verb};
use crate::win::com::co_task_string;
use std::sync::atomic::{AtomicUsize, Ordering};
use windows::core::{implement, Result};
use windows::Win32::Foundation::{S_FALSE, S_OK};
use windows::Win32::System::Com::{
    IAdviseSink, IEnumFORMATETC, IEnumFORMATETC_Impl, IEnumSTATDATA, IEnumSTATDATA_Impl,
    FORMATETC, STATDATA,
};
use std::mem::ManuallyDrop;
use windows::Win32::System::Ole::{IEnumOLEVERB, IEnumOLEVERB_Impl, OLEVERB, OLEIVERB};
use windows::Win32::UI::WindowsAndMessaging::MENU_ITEM_FLAGS;

/// Enumerates the object's OLE verbs (`&Open`, `&Edit`).
#[implement(IEnumOLEVERB)]
pub struct VerbEnumerator {
    verbs: Vec<Verb>,
    index: AtomicUsize,
}

impl VerbEnumerator {
    pub fn new(verbs: Vec<Verb>) -> Self {
        Self { verbs, index: AtomicUsize::new(0) }
    }
}

impl IEnumOLEVERB_Impl for VerbEnumerator_Impl {
    fn Next(&self, celt: u32, rgelt: *mut OLEVERB, pceltfetched: *mut u32) -> Result<()> {
        if rgelt.is_null() && celt > 0 {
            return Err(windows::Win32::Foundation::E_POINTER.into());
        }
        let start = self.index.load(Ordering::SeqCst);
        let mut fetched = 0u32;
        for offset in 0..celt as usize {
            let Some(verb) = self.verbs.get(start + offset) else {
                break;
            };
            let entry = OLEVERB {
                lVerb: OLEIVERB(verb.id),
                lpszVerbName: unsafe { co_task_string(verb.name) },
                fuFlags: MENU_ITEM_FLAGS(verb.flags),
                grfAttribs: verb.attribs,
            };
            unsafe {
                rgelt.add(offset).write(entry);
            }
            fetched += 1;
        }
        self.index.store(start + fetched as usize, Ordering::SeqCst);
        if !pceltfetched.is_null() {
            unsafe {
                pceltfetched.write(fetched);
            }
        }
        Ok(())
    }

    fn Skip(&self, celt: u32) -> Result<()> {
        let current = self.index.load(Ordering::SeqCst);
        let next = (current + celt as usize).min(self.verbs.len());
        self.index.store(next, Ordering::SeqCst);
        if next >= self.verbs.len() && celt > 0 {
            return Err(S_FALSE.into());
        }
        Ok(())
    }

    fn Reset(&self) -> Result<()> {
        self.index.store(0, Ordering::SeqCst);
        Ok(())
    }

    fn Clone(&self) -> Result<IEnumOLEVERB> {
        let copy = VerbEnumerator {
            verbs: self.verbs.clone(),
            index: AtomicUsize::new(self.index.load(Ordering::SeqCst)),
        };
        Ok(copy.into())
    }
}

/// One advisory connection as reported by `IEnumSTATDATA`.
#[derive(Clone)]
pub struct StatDataEntry {
    pub formatetc: FORMATETC,
    pub advf: u32,
    pub sink: IAdviseSink,
    pub cookie: u32,
}

/// Enumerates the object's advisory connections.
#[implement(IEnumSTATDATA)]
pub struct StatDataEnumerator {
    entries: Vec<StatDataEntry>,
    index: AtomicUsize,
}

impl StatDataEnumerator {
    pub fn new(entries: Vec<StatDataEntry>) -> Self {
        Self { entries, index: AtomicUsize::new(0) }
    }
}

impl IEnumSTATDATA_Impl for StatDataEnumerator_Impl {
    fn Next(&self, celt: u32, rgelt: *mut STATDATA, pceltfetched: *mut u32) -> Result<()> {
        if rgelt.is_null() && celt > 0 {
            return Err(windows::Win32::Foundation::E_POINTER.into());
        }
        let start = self.index.load(Ordering::SeqCst);
        let mut fetched = 0u32;
        for offset in 0..celt as usize {
            let Some(entry) = self.entries.get(start + offset) else {
                break;
            };
            let value = STATDATA {
                formatetc: entry.formatetc,
                advf: entry.advf,
                pAdvSink: ManuallyDrop::new(Some(entry.sink.clone())),
                dwConnection: entry.cookie,
            };
            unsafe {
                rgelt.add(offset).write(value);
            }
            fetched += 1;
        }
        self.index.store(start + fetched as usize, Ordering::SeqCst);
        if !pceltfetched.is_null() {
            unsafe {
                pceltfetched.write(fetched);
            }
        }
        if fetched == celt {
            Ok(())
        } else {
            Err(S_FALSE.into())
        }
    }

    fn Skip(&self, celt: u32) -> Result<()> {
        let current = self.index.load(Ordering::SeqCst);
        let next = (current + celt as usize).min(self.entries.len());
        self.index.store(next, Ordering::SeqCst);
        if next >= self.entries.len() && celt > 0 {
            return Err(S_FALSE.into());
        }
        Ok(())
    }

    fn Reset(&self) -> Result<()> {
        self.index.store(0, Ordering::SeqCst);
        Ok(())
    }

    fn Clone(&self) -> Result<IEnumSTATDATA> {
        let copy = StatDataEnumerator {
            entries: self.entries.clone(),
            index: AtomicUsize::new(self.index.load(Ordering::SeqCst)),
        };
        Ok(copy.into())
    }
}

/// Enumerates the formats the data object offers.
#[implement(IEnumFORMATETC)]
pub struct FormatEnumerator {
    formats: Vec<FormatSpec>,
    index: AtomicUsize,
}

impl FormatEnumerator {
    pub fn new(formats: Vec<FormatSpec>) -> Self {
        Self { formats, index: AtomicUsize::new(0) }
    }
}

impl IEnumFORMATETC_Impl for FormatEnumerator_Impl {
    fn Next(&self, celt: u32, rgelt: *mut FORMATETC, pceltfetched: *mut u32) -> windows::core::HRESULT {
        if rgelt.is_null() && celt > 0 {
            return windows::Win32::Foundation::E_POINTER;
        }
        let start = self.index.load(Ordering::SeqCst);
        let mut fetched = 0u32;
        for offset in 0..celt as usize {
            let Some(spec) = self.formats.get(start + offset) else {
                break;
            };
            let entry = FORMATETC {
                cfFormat: spec.cf,
                ptd: std::ptr::null_mut(),
                dwAspect: spec.aspect,
                lindex: spec.lindex,
                tymed: spec.tymed,
            };
            unsafe {
                rgelt.add(offset).write(entry);
            }
            fetched += 1;
        }
        self.index.store(start + fetched as usize, Ordering::SeqCst);
        if !pceltfetched.is_null() {
            unsafe {
                pceltfetched.write(fetched);
            }
        }
        if fetched == celt {
            S_OK
        } else {
            S_FALSE
        }
    }

    fn Skip(&self, celt: u32) -> Result<()> {
        let current = self.index.load(Ordering::SeqCst);
        let next = (current + celt as usize).min(self.formats.len());
        self.index.store(next, Ordering::SeqCst);
        if next >= self.formats.len() && celt > 0 {
            return Err(S_FALSE.into());
        }
        Ok(())
    }

    fn Reset(&self) -> Result<()> {
        self.index.store(0, Ordering::SeqCst);
        Ok(())
    }

    fn Clone(&self) -> Result<IEnumFORMATETC> {
        let copy = FormatEnumerator {
            formats: self.formats.clone(),
            index: AtomicUsize::new(self.index.load(Ordering::SeqCst)),
        };
        Ok(copy.into())
    }
}
