//! macOS clipboard flavours and NSPasteboard writer and reader.
//!
//! One equation is copied as a set of plain flavours: the lossless payload
//! under `org.formularly.equation`, the drawn picture as PNG (payload in an
//! `iTXt` chunk) and SVG (payload in `<metadata>`), rich text/HTML fallbacks
//! and LaTeX/plain text. Word and PowerPoint for Mac paste the picture
//! directly; the generated Office macros read the custom pasteboard type to
//! insert an editable Formularly equation.
//!
//! The flavour builder is ordinary Rust and is covered by unit tests on every
//! platform. The NSPasteboard calls use the Objective-C runtime directly on
//! macOS; they need a Mac to run.

use formularly_ooxml::clipboard::{attach_png_payload, attach_svg_payload, build_html_document, build_rtf};
use serde_json::Value;

pub const TYPE_JSON: &str = "org.formularly.equation";
pub const TYPE_PNG: &str = "public.png";
pub const TYPE_TIFF: &str = "public.tiff";
pub const TYPE_SVG: &str = "public.svg-image";
pub const TYPE_HTML: &str = "public.html";
pub const TYPE_RTF: &str = "public.rtf";
pub const TYPE_PLAIN: &str = "public.utf8-plain-text";
pub const TYPE_LATEX: &str = "org.formularly.latex";

/// Build the pasteboard type/data pairs for one rendered equation.
pub fn clipboard_flavours(
    payload_value: &Value,
    payload_json: &str,
    png: &[u8],
    svg: &str,
    latex: &str,
) -> Vec<(String, Vec<u8>)> {
    let payload_bytes = payload_json.as_bytes();
    let attached_png = attach_png_payload(png, payload_bytes, None).ok();
    let attached_svg = attach_svg_payload(svg.as_bytes(), payload_bytes, "metadata").ok();
    let html = build_html_document(
        payload_value,
        payload_bytes,
        attached_png.as_deref(),
        attached_svg.as_deref(),
        false,
        false,
    );
    let rtf = build_rtf(payload_value, payload_bytes, attached_png.as_deref());
    let plain = if latex.trim().is_empty() {
        payload_value
            .get("latex")
            .and_then(Value::as_str)
            .filter(|text| !text.trim().is_empty())
            .unwrap_or("Equation")
            .to_string()
    } else {
        latex.to_string()
    };

    let mut out: Vec<(String, Vec<u8>)> = Vec::new();
    out.push((TYPE_JSON.to_string(), payload_bytes.to_vec()));
    if let Some(png) = attached_png {
        out.push((TYPE_PNG.to_string(), png));
    }
    if let Some(svg) = attached_svg {
        out.push((TYPE_SVG.to_string(), svg));
    }
    out.push((TYPE_HTML.to_string(), html.into_bytes()));
    out.push((TYPE_RTF.to_string(), rtf));
    out.push((TYPE_PLAIN.to_string(), plain.clone().into_bytes()));
    if !latex.trim().is_empty() {
        out.push((TYPE_LATEX.to_string(), latex.as_bytes().to_vec()));
    }
    out
}

/// Write every flavour to the general pasteboard. On macOS a TIFF rendering of
/// the PNG is added as well, because some Office paste paths look for
/// `public.tiff` rather than `public.png`.
#[cfg(target_os = "macos")]
pub fn write_pasteboard(flavours: &[(String, Vec<u8>)]) -> Result<(), String> {
    mac::write(flavours)
}

#[cfg(not(target_os = "macos"))]
pub fn write_pasteboard(_flavours: &[(String, Vec<u8>)]) -> Result<(), String> {
    Err("the macOS pasteboard is only available on macOS".to_string())
}

/// The Formularly equation on the general pasteboard, as payload JSON text, or
/// `None` when the clipboard holds something else.
#[cfg(target_os = "macos")]
pub fn read_equation_payload() -> Result<Option<String>, String> {
    equation_payload_text(mac::read(TYPE_JSON)?)
}

#[cfg(not(target_os = "macos"))]
pub fn read_equation_payload() -> Result<Option<String>, String> {
    Ok(None)
}

/// The plain text on the general pasteboard, whichever program copied it, or
/// `None` when the clipboard holds no text.
#[cfg(target_os = "macos")]
pub fn read_plain_text() -> Result<Option<String>, String> {
    Ok(plain_text(mac::read(TYPE_PLAIN)?))
}

#[cfg(not(target_os = "macos"))]
pub fn read_plain_text() -> Result<Option<String>, String> {
    Ok(None)
}

/// Payload text from the raw pasteboard data; trailing NUL bytes are ignored.
#[cfg_attr(not(target_os = "macos"), allow(dead_code))]
fn equation_payload_text(data: Option<Vec<u8>>) -> Result<Option<String>, String> {
    let Some(bytes) = data else { return Ok(None) };
    let end = bytes.iter().rposition(|byte| *byte != 0).map(|i| i + 1).unwrap_or(0);
    let text = String::from_utf8(bytes[..end].to_vec())
        .map_err(|_| "the clipboard equation data is not UTF-8".to_string())?;
    Ok(if text.trim().is_empty() { None } else { Some(text) })
}

#[cfg_attr(not(target_os = "macos"), allow(dead_code))]
fn plain_text(data: Option<Vec<u8>>) -> Option<String> {
    let text = String::from_utf8_lossy(&data?).into_owned();
    if text.trim().is_empty() {
        None
    } else {
        Some(text)
    }
}

#[cfg(target_os = "macos")]
mod mac {
    use std::ffi::{c_void, CString};

    type Id = *mut c_void;

    #[link(name = "AppKit", kind = "framework")]
    extern "C" {}
    #[link(name = "Foundation", kind = "framework")]
    extern "C" {}

    extern "C" {
        fn objc_getClass(name: *const u8) -> Id;
        fn sel_registerName(name: *const u8) -> *mut c_void;
        fn objc_msgSend();
    }

    unsafe fn class(name: &str) -> Id {
        let c = CString::new(name).unwrap();
        objc_getClass(c.as_ptr() as *const u8)
    }

    unsafe fn selector(name: &str) -> *mut c_void {
        let c = CString::new(name).unwrap();
        sel_registerName(c.as_ptr() as *const u8)
    }

    unsafe fn send0(obj: Id, name: &str) -> Id {
        let f: extern "C" fn(Id, *mut c_void) -> Id = std::mem::transmute(objc_msgSend as *const ());
        f(obj, selector(name))
    }

    unsafe fn send1(obj: Id, name: &str, a: Id) -> Id {
        let f: extern "C" fn(Id, *mut c_void, Id) -> Id = std::mem::transmute(objc_msgSend as *const ());
        f(obj, selector(name), a)
    }

    unsafe fn send2(obj: Id, name: &str, a: Id, b: Id) -> Id {
        let f: extern "C" fn(Id, *mut c_void, Id, Id) -> Id =
            std::mem::transmute(objc_msgSend as *const ());
        f(obj, selector(name), a, b)
    }

    unsafe fn send_void_id(obj: Id, name: &str, a: Id) {
        let f: extern "C" fn(Id, *mut c_void, Id) = std::mem::transmute(objc_msgSend as *const ());
        f(obj, selector(name), a);
    }

    unsafe fn send_void(obj: Id, name: &str) {
        let f: extern "C" fn(Id, *mut c_void) = std::mem::transmute(objc_msgSend as *const ());
        f(obj, selector(name));
    }

    unsafe fn send_isize(obj: Id, name: &str) -> isize {
        let f: extern "C" fn(Id, *mut c_void) -> isize =
            std::mem::transmute(objc_msgSend as *const ());
        f(obj, selector(name))
    }

    unsafe fn send_isize2(obj: Id, name: &str, a: Id, b: Id) -> isize {
        let f: extern "C" fn(Id, *mut c_void, Id, Id) -> isize =
            std::mem::transmute(objc_msgSend as *const ());
        f(obj, selector(name), a, b)
    }

    unsafe fn send_bool2(obj: Id, name: &str, a: Id, b: Id) -> i8 {
        let f: extern "C" fn(Id, *mut c_void, Id, Id) -> i8 =
            std::mem::transmute(objc_msgSend as *const ());
        f(obj, selector(name), a, b)
    }

    unsafe fn send_cstr(obj: Id, name: &str, text: &str) -> Id {
        let c = CString::new(text).unwrap_or_else(|_| CString::new("").unwrap());
        let f: extern "C" fn(Id, *mut c_void, *const u8) -> Id =
            std::mem::transmute(objc_msgSend as *const ());
        f(obj, selector(name), c.as_ptr() as *const u8)
    }

    unsafe fn send_bytes(obj: Id, name: &str, bytes: &[u8]) -> Id {
        let f: extern "C" fn(Id, *mut c_void, *const c_void, usize) -> Id =
            std::mem::transmute(objc_msgSend as *const ());
        f(obj, selector(name), bytes.as_ptr() as *const c_void, bytes.len())
    }

    unsafe fn nsstring(text: &str) -> Id {
        send_cstr(class("NSString"), "stringWithUTF8String:", text)
    }

    unsafe fn nsdata(bytes: &[u8]) -> Id {
        send_bytes(class("NSData"), "dataWithBytes:length:", bytes)
    }

    pub fn write(flavours: &[(String, Vec<u8>)]) -> Result<(), String> {
        if flavours.is_empty() {
            return Err("no clipboard flavours were built".to_string());
        }
        unsafe {
            let pool = send0(class("NSAutoreleasePool"), "alloc");
            let pool = send0(pool, "init");
            let result = write_inner(flavours);
            if pool != std::ptr::null_mut() {
                send_void(pool, "drain");
            }
            result
        }
    }

    /// The data stored under one pasteboard type, or `None` when the clipboard
    /// does not offer that type.
    pub fn read(kind: &str) -> Result<Option<Vec<u8>>, String> {
        unsafe {
            let pool = send0(send0(class("NSAutoreleasePool"), "alloc"), "init");
            let pasteboard = send0(class("NSPasteboard"), "generalPasteboard");
            let result = if pasteboard.is_null() {
                Err("the general pasteboard is unavailable".to_string())
            } else {
                let data = send1(pasteboard, "dataForType:", nsstring(kind));
                Ok(if data.is_null() { None } else { Some(nsdata_bytes(data)) })
            };
            if !pool.is_null() {
                send_void(pool, "drain");
            }
            result
        }
    }

    unsafe fn write_inner(flavours: &[(String, Vec<u8>)]) -> Result<(), String> {
        let pasteboard = send0(class("NSPasteboard"), "generalPasteboard");
        if pasteboard.is_null() {
            return Err("the general pasteboard is unavailable".to_string());
        }
        let mut entries: Vec<(String, Vec<u8>)> = flavours.to_vec();
        // Some Office paste paths ask for public.tiff rather than public.png.
        if let Some((_, png)) = flavours.iter().find(|(name, _)| name == super::TYPE_PNG) {
            let data = nsdata(png);
            let allocated = send0(class("NSImage"), "alloc");
            let image = if allocated.is_null() { allocated } else { send1(allocated, "initWithData:", data) };
            if !image.is_null() {
                let tiff = send_void_ret(image, "TIFFRepresentation");
                let tiff_bytes = nsdata_bytes(tiff);
                if !tiff_bytes.is_empty() {
                    entries.push((super::TYPE_TIFF.to_string(), tiff_bytes));
                }
            }
        }
        let types = send0(class("NSMutableArray"), "array");
        for (name, _) in &entries {
            send_void_id(types, "addObject:", nsstring(name));
        }
        send_isize(pasteboard, "clearContents");
        send_isize2(pasteboard, "declareTypes:owner:", types, std::ptr::null_mut());
        for (name, bytes) in &entries {
            let data = nsdata(bytes);
            if data.is_null() {
                return Err(format!("could not allocate clipboard data for {name}"));
            }
            let ok = send_bool2(pasteboard, "setData:forType:", data, nsstring(name));
            if ok == 0 {
                return Err(format!("the pasteboard refused type {name}"));
            }
        }
        Ok(())
    }

    unsafe fn send_void_ret(obj: Id, name: &str) -> Id {
        let f: extern "C" fn(Id, *mut c_void) -> Id = std::mem::transmute(objc_msgSend as *const ());
        f(obj, selector(name))
    }

    unsafe fn nsdata_bytes(data: Id) -> Vec<u8> {
        if data.is_null() {
            return Vec::new();
        }
        let bytes_fn: extern "C" fn(Id, *mut c_void) -> *const u8 =
            std::mem::transmute(objc_msgSend as *const ());
        let len_fn: extern "C" fn(Id, *mut c_void) -> usize =
            std::mem::transmute(objc_msgSend as *const ());
        let ptr = bytes_fn(data, selector("bytes"));
        let len = len_fn(data, selector("length"));
        if ptr.is_null() || len == 0 {
            return Vec::new();
        }
        std::slice::from_raw_parts(ptr, len).to_vec()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use formularly_ooxml::clipboard::{extract_html, extract_png_payload, extract_rtf, extract_svg_payload};

    fn tiny_png() -> Vec<u8> {
        use base64::Engine as _;
        base64::engine::general_purpose::STANDARD
            .decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
            .unwrap()
    }

    #[test]
    fn flavours_carry_the_payload_everywhere() {
        let payload_json = r#"{"format":"formularly-equation","version":1,"id":"eq_0123456789AB","rev":2,"kind":"display","ast":{"type":"math","children":[]},"latex":"x^2","sha256":"0000000000000000000000000000000000000000000000000000000000000000"}"#;
        let payload: Value = serde_json::from_str(payload_json).unwrap();
        let png = tiny_png();
        let svg = r#"<svg xmlns="http://www.w3.org/2000/svg" width="10pt" height="10pt"></svg>"#;
        let flavours = clipboard_flavours(&payload, payload_json, &png, svg, "x^2");
        let names: Vec<&str> = flavours.iter().map(|(name, _)| name.as_str()).collect();
        assert!(names.contains(&TYPE_JSON));
        assert!(names.contains(&TYPE_PNG));
        assert!(names.contains(&TYPE_SVG));
        assert!(names.contains(&TYPE_HTML));
        assert!(names.contains(&TYPE_RTF));
        assert!(names.contains(&TYPE_PLAIN));
        assert!(names.contains(&TYPE_LATEX));

        let get = |name: &str| {
            flavours
                .iter()
                .find(|(key, _)| key == name)
                .map(|(_, value)| value.clone())
                .unwrap()
        };
        assert_eq!(get(TYPE_JSON), payload_json.as_bytes());
        let png_payload = extract_png_payload(&get(TYPE_PNG), None).expect("png payload");
        assert_eq!(String::from_utf8(png_payload).unwrap(), payload_json);
        let svg_payload = extract_svg_payload(&get(TYPE_SVG), "metadata").expect("svg payload");
        assert_eq!(String::from_utf8(svg_payload).unwrap(), payload_json);
        assert!(extract_html(&String::from_utf8_lossy(&get(TYPE_HTML))).payload_bytes.is_some());
        assert!(extract_rtf(&get(TYPE_RTF)).payload_bytes.is_some());
        assert_eq!(String::from_utf8(get(TYPE_PLAIN)).unwrap(), "x^2");
        let html = get(TYPE_HTML);
        assert!(String::from_utf8_lossy(&html).contains("<html"));
    }

    #[test]
    fn equation_data_is_read_as_payload_text() {
        assert_eq!(equation_payload_text(None).unwrap(), None);
        assert_eq!(equation_payload_text(Some(Vec::new())).unwrap(), None);
        assert_eq!(equation_payload_text(Some(b"{\"rev\":1}\0\0".to_vec())).unwrap().as_deref(), Some("{\"rev\":1}"));
        assert!(equation_payload_text(Some(vec![0xff, 0xfe, 0x41])).is_err());
    }

    #[test]
    fn plain_text_is_kept_as_it_was_copied() {
        assert_eq!(plain_text(None), None);
        assert_eq!(plain_text(Some(b" \n".to_vec())), None);
        assert_eq!(plain_text(Some("  \u{3b1} + 1\n".as_bytes().to_vec())).as_deref(), Some("  \u{3b1} + 1\n"));
    }

    #[test]
    fn untitled_equation_still_has_plain_text() {
        let payload_json = r#"{"format":"formularly-equation","version":1,"id":"eq_0123456789AB","rev":1,"kind":"inline","ast":{"type":"math","children":[]},"latex":"","sha256":"0000000000000000000000000000000000000000000000000000000000000000"}"#;
        let payload: Value = serde_json::from_str(payload_json).unwrap();
        let flavours = clipboard_flavours(
            &payload,
            payload_json,
            &tiny_png(),
            r#"<svg xmlns="http://www.w3.org/2000/svg"></svg>"#,
            "",
        );
        let plain = flavours
            .iter()
            .find(|(name, _)| name == TYPE_PLAIN)
            .map(|(_, value)| String::from_utf8_lossy(value).to_string())
            .unwrap();
        assert_eq!(plain, "Equation");
        assert!(!flavours.iter().any(|(name, _)| name == TYPE_LATEX));
    }
}
