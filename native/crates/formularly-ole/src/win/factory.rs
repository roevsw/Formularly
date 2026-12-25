//! The class factory COM asks for when Word or PowerPoint activates an
//! embedded equation.

use crate::win::object::FormularlyObject;
use crate::win::ServerShared;
use core::ffi::c_void;
use std::sync::Arc;
use windows::core::{implement, Error, GUID, Interface, IUnknown, Result};
use windows::Win32::Foundation::{BOOL, CLASS_E_NOAGGREGATION, E_POINTER};
use windows::Win32::System::Com::{IClassFactory, IClassFactory_Impl};

/// Class factory for `Formularly.Equation`.
#[implement(IClassFactory)]
pub struct ClassFactory {
    shared: Arc<ServerShared>,
}

impl ClassFactory {
    pub fn new(shared: Arc<ServerShared>) -> Self {
        Self { shared }
    }
}

impl IClassFactory_Impl for ClassFactory_Impl {
    fn CreateInstance(
        &self,
        punkouter: Option<&IUnknown>,
        riid: *const GUID,
        ppvobject: *mut *mut c_void,
    ) -> Result<()> {
        if punkouter.is_some() {
            return Err(CLASS_E_NOAGGREGATION.into());
        }
        if riid.is_null() || ppvobject.is_null() {
            return Err(E_POINTER.into());
        }
        let object = FormularlyObject::new(self.shared.clone());
        self.shared.object_created();
        let unknown: IUnknown = object.into();
        // Query the interface the caller asked for. Dropping `unknown` at the
        // end of the function releases the initial interface pointer; the
        // returned interface holds its own count.
        let hr = unsafe { unknown.query(riid, ppvobject) };
        if hr.is_ok() {
            Ok(())
        } else {
            Err(Error::from(hr))
        }
    }

    fn LockServer(&self, flock: BOOL) -> Result<()> {
        self.shared.lock_server(flock.0 != 0);
        Ok(())
    }
}
