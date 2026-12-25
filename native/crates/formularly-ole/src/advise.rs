//! Portable bookkeeping for OLE advisory connections.
//!
//! Containers register for data changes with `IDataObject::DAdvise`, for view
//! changes with `IViewObject::SetAdvise` and for lifetime events with
//! `IOleObject::Advise`. The validation of a requested format and the choice
//! of what a notification should carry are pure logic; the COM layer in
//! `win::object` only marshals the sinks and makes the calls.

use crate::protocol::{FormatQueryError, FormatSpec, DVASPECT_CONTENT};

/// Do not send data with the notification; the container will call
/// `IDataObject::GetData` when it needs the value.
pub const ADVF_NODATA: u32 = 0x1;
/// Send an initial notification when the connection is made.
pub const ADVF_PRIMEFIRST: u32 = 0x2;
/// Remove the connection after the first notification.
pub const ADVF_ONLYONCE: u32 = 0x4;
/// Send a last notification carrying the data before the object goes away.
pub const ADVF_DATAONSTOP: u32 = 0x40;

/// The wildcard aspect value an OLE container uses to mean every aspect.
pub const DVASPECT_WILDCARD: u32 = u32::MAX;
/// The wildcard medium value an OLE container uses to mean every medium.
pub const TYMED_WILDCARD: u32 = u32::MAX;

/// The parts of a `FORMATETC` that matter for an advisory connection.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct AdviseFormat {
    pub cf: u16,
    /// True when the caller supplied a target device. Wildcard advises have
    /// no target device; the object renders for the default device only.
    pub target_device: bool,
    pub aspect: u32,
    pub lindex: i32,
    pub tymed: u32,
}

/// What one data-change notification should carry.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct NotificationPlan {
    /// The format entry the connection registered for; `None` for a wildcard
    /// connection that is interested in every change.
    pub spec: Option<FormatSpec>,
    /// The connection asked for no data with the notification.
    pub nodata: bool,
    /// The connection ends after this notification.
    pub only_once: bool,
    /// The `FORMATETC` to pass to `IAdviseSink::OnDataChange`.
    pub formatetc: AdviseFormat,
}

impl AdviseFormat {
    pub const fn new(cf: u16, target_device: bool, aspect: u32, lindex: i32, tymed: u32) -> Self {
        Self { cf, target_device, aspect, lindex, tymed }
    }

    /// A connection for one concrete clipboard format.
    pub const fn of(cf: u16, tymed: u32) -> Self {
        Self::new(cf, false, DVASPECT_CONTENT, -1, tymed)
    }

    /// True for the OLE wildcard advise: no format, no target device, every
    /// aspect, index `-1` and every medium. The object accepts it and treats
    /// it as interest in every change.
    pub fn is_wildcard(&self) -> bool {
        self.cf == 0
            && !self.target_device
            && self.aspect == DVASPECT_WILDCARD
            && self.lindex == -1
            && self.tymed == TYMED_WILDCARD
    }

    /// Validate the requested format against the formats the object can
    /// notify about.
    ///
    /// Returns the matching format entry, or `None` for the wildcard advise.
    /// Validation reports the same error codes as `IDataObject::QueryGetData`:
    /// the invalid field is reported first, worst case the format.
    pub fn resolve(&self, supported: &[FormatSpec]) -> Result<Option<FormatSpec>, FormatQueryError> {
        if self.is_wildcard() {
            return Ok(None);
        }
        if self.lindex != -1 {
            return Err(FormatQueryError::Index);
        }
        if self.aspect != DVASPECT_CONTENT && self.aspect != DVASPECT_WILDCARD {
            return Err(FormatQueryError::Aspect);
        }
        if self.cf == 0 {
            return Err(FormatQueryError::Format);
        }
        let spec = supported
            .iter()
            .copied()
            .find(|spec| spec.cf == self.cf)
            .ok_or(FormatQueryError::Format)?;
        if self.aspect != DVASPECT_WILDCARD && self.aspect != spec.aspect {
            return Err(FormatQueryError::Aspect);
        }
        if self.tymed != TYMED_WILDCARD && (self.tymed & spec.tymed) == 0 {
            return Err(FormatQueryError::Tymed);
        }
        Ok(Some(spec))
    }

    /// The `FORMATETC` a notification on this connection carries, given the
    /// medium that was actually built (or `TYMED_NULL` when there is none).
    pub fn notification_format(&self, spec: Option<FormatSpec>, medium_tymed: u32) -> AdviseFormat {
        match spec {
            Some(spec) => AdviseFormat {
                cf: spec.cf,
                target_device: false,
                aspect: spec.aspect,
                lindex: spec.lindex,
                tymed: if medium_tymed != 0 { medium_tymed } else { spec.tymed },
            },
            None => AdviseFormat {
                cf: self.cf,
                target_device: false,
                aspect: if self.aspect == DVASPECT_WILDCARD {
                    DVASPECT_CONTENT
                } else {
                    self.aspect
                },
                lindex: -1,
                tymed: medium_tymed,
            },
        }
    }

    /// Plan a data-change notification for a connection with these advise
    /// flags. A connection without `ADVF_NODATA` expects the data to be
    /// pushed with the notification; `ADVF_DATAONSTOP` alone does not turn a
    /// normal connection into a no-data one.
    pub fn plan(&self, advf: u32, supported: &[FormatSpec]) -> Result<NotificationPlan, FormatQueryError> {
        let spec = self.resolve(supported)?;
        let nodata = advf & ADVF_NODATA != 0;
        let only_once = advf & ADVF_ONLYONCE != 0;
        let formatetc = if nodata {
            let mut format = self.notification_format(spec, 0);
            format.tymed = 0;
            format
        } else {
            let tymed = spec.map(|spec| spec.tymed).unwrap_or(0);
            self.notification_format(spec, tymed)
        };
        Ok(NotificationPlan { spec, nodata, only_once, formatetc })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::protocol::{
        potential_format_table, CF_ENHMETAFILE, CF_METAFILEPICT, CF_TEXT, CF_UNICODETEXT,
        ClipboardFormats, TYMED_ENHMF, TYMED_HGLOBAL, TYMED_MFPICT,
    };

    #[test]
    fn wildcard_advise_is_accepted() {
        let ids = ClipboardFormats::sample();
        let supported = potential_format_table(&ids);
        let wildcard = AdviseFormat::new(0, false, DVASPECT_WILDCARD, -1, TYMED_WILDCARD);
        assert!(wildcard.is_wildcard());
        assert_eq!(wildcard.resolve(&supported), Ok(None));
        let plan = wildcard.plan(ADVF_NODATA, &supported).unwrap();
        assert!(plan.spec.is_none());
        assert!(plan.nodata);
        assert_eq!(plan.formatetc.cf, 0);
        assert_eq!(plan.formatetc.aspect, DVASPECT_CONTENT);
        assert_eq!(plan.formatetc.lindex, -1);
        assert_eq!(plan.formatetc.tymed, 0);
        // A target device turns it into an ordinary (invalid) request.
        let with_target = AdviseFormat::new(0, true, DVASPECT_WILDCARD, -1, TYMED_WILDCARD);
        assert!(!with_target.is_wildcard());
        assert_eq!(with_target.resolve(&supported), Err(FormatQueryError::Format));
    }

    #[test]
    fn classic_and_enhanced_metafile_connections_are_accepted() {
        let ids = ClipboardFormats::sample();
        let supported = potential_format_table(&ids);
        let mf = AdviseFormat::of(CF_METAFILEPICT, TYMED_MFPICT);
        let spec = mf.resolve(&supported).unwrap().expect("metafile picture spec");
        assert_eq!(spec.cf, CF_METAFILEPICT);
        assert_eq!(spec.tymed, TYMED_MFPICT);
        // The same clipboard format under global memory is a different medium.
        assert_eq!(
            AdviseFormat::of(CF_METAFILEPICT, TYMED_HGLOBAL).resolve(&supported),
            Err(FormatQueryError::Tymed)
        );
        let emf = AdviseFormat::of(CF_ENHMETAFILE, TYMED_ENHMF);
        assert_eq!(emf.resolve(&supported).unwrap().unwrap().cf, CF_ENHMETAFILE);
        // A wildcard medium matches either presentation.
        let any_medium = AdviseFormat::new(CF_METAFILEPICT, false, DVASPECT_CONTENT, -1, TYMED_WILDCARD);
        assert_eq!(any_medium.resolve(&supported).unwrap().unwrap().tymed, TYMED_MFPICT);
    }

    #[test]
    fn text_custom_and_unknown_formats_are_checked() {
        let ids = ClipboardFormats::sample();
        let supported = potential_format_table(&ids);
        for cf in [CF_UNICODETEXT, CF_TEXT, ids.equation_data, ids.equation, ids.latex, ids.png, ids.svg] {
            let format = AdviseFormat::of(cf, TYMED_WILDCARD);
            let expected = if cf == ids.latex || cf == ids.equation_data || cf == ids.equation || cf == CF_UNICODETEXT || cf == CF_TEXT || cf == ids.png || cf == ids.svg {
                TYMED_HGLOBAL
            } else {
                TYMED_HGLOBAL
            };
            assert!(format.resolve(&supported).is_ok(), "cf {cf:#x}");
            assert_eq!(format.resolve(&supported).unwrap().unwrap().tymed, expected);
        }
        assert_eq!(
            AdviseFormat::of(0xFFFF, TYMED_WILDCARD).resolve(&supported),
            Err(FormatQueryError::Format)
        );
        assert_eq!(
            AdviseFormat::new(CF_TEXT, false, DVASPECT_CONTENT, 0, TYMED_HGLOBAL).resolve(&supported),
            Err(FormatQueryError::Index)
        );
        assert_eq!(
            AdviseFormat::new(CF_TEXT, false, 4, -1, TYMED_HGLOBAL).resolve(&supported),
            Err(FormatQueryError::Aspect)
        );
        // A partial wildcard is not the OLE wildcard.
        assert_eq!(
            AdviseFormat::new(0, false, DVASPECT_CONTENT, -1, TYMED_HGLOBAL).resolve(&supported),
            Err(FormatQueryError::Format)
        );
    }

    #[test]
    fn advise_flags_select_whether_data_is_pushed() {
        let ids = ClipboardFormats::sample();
        let supported = potential_format_table(&ids);
        let mf = AdviseFormat::of(CF_METAFILEPICT, TYMED_MFPICT);
        // The flags measured from Word: 0x0 wants the picture pushed.
        let push = mf.plan(0, &supported).unwrap();
        assert!(!push.nodata);
        assert!(!push.only_once);
        assert_eq!(push.spec.unwrap().tymed, TYMED_MFPICT);
        assert_eq!(push.formatetc.cf, CF_METAFILEPICT);
        assert_eq!(push.formatetc.tymed, TYMED_MFPICT);
        // 0x40 is ADVF_DATAONSTOP, not ADVF_NODATA: the new picture is still
        // pushed with the notification.
        let data_on_stop = mf.plan(ADVF_DATAONSTOP, &supported).unwrap();
        assert!(!data_on_stop.nodata);
        assert_eq!(data_on_stop.formatetc.tymed, TYMED_MFPICT);
        // ADVF_NODATA asks for an empty medium; the container fetches the data.
        let nodata = mf.plan(ADVF_NODATA, &supported).unwrap();
        assert!(nodata.nodata);
        assert_eq!(nodata.formatetc.tymed, 0);
        // ADVF_ONLYONCE ends the connection after the notification.
        let once = mf.plan(ADVF_ONLYONCE | ADVF_PRIMEFIRST, &supported).unwrap();
        assert!(once.only_once);
        assert!(!once.nodata);
    }

    #[test]
    fn notification_format_uses_the_medium_that_was_built() {
        let ids = ClipboardFormats::sample();
        let supported = potential_format_table(&ids);
        let mf = AdviseFormat::new(CF_METAFILEPICT, false, TYMED_WILDCARD, -1, TYMED_WILDCARD);
        let spec = mf.resolve(&supported).unwrap();
        let format = mf.notification_format(spec, TYMED_MFPICT);
        assert_eq!(format.cf, CF_METAFILEPICT);
        assert_eq!(format.aspect, DVASPECT_CONTENT);
        assert_eq!(format.lindex, -1);
        assert_eq!(format.tymed, TYMED_MFPICT);
        // With no medium built the format still names the requested entry.
        let empty = mf.notification_format(spec, 0);
        assert_eq!(empty.tymed, TYMED_MFPICT);
    }
}
