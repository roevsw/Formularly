//! Formularly equation objects: compound files, OLE streams and anchors.

pub mod advise;
pub mod cfb;
pub mod embed;
pub mod oleobject;

pub use cfb::{
    cfb_name_key, clsid_from_str, clsid_to_str, is_cfb, read_cfb, validate_name, write_cfb,
    CfbError, CfbValidation, CompoundFile, DirEntry, Entry, Storage, CFB_SIGNATURE,
    COLOR_BLACK, COLOR_RED, DIFSECT, ENDOFCHAIN, FATSECT, FREESECT, HEADER_SIZE,
    MINI_SECTOR_SIZE, MINI_STREAM_CUTOFF, NOSTREAM, OBJ_ROOT, OBJ_STORAGE, OBJ_STREAM,
    V3_SECTOR_SIZE, V4_SECTOR_SIZE,
};
pub use embed::{
    baseline_position_half_points, format_pt, object_id_for, pptx_graphic_frame_xml, pt_to_emu,
    pt_to_twips, relative_target, rels_source_part, resolve_target, word_inline_run_xml,
    word_ole_object_xml, EmbeddedEquation, PptxFrameOptions, WordAnchorOptions,
    CT_OLE_OBJECT, EMU_PER_POINT, OBJ_INFO_URI, RT_IMAGE, RT_OLE_OBJECT, TWIPS_PER_POINT,
    VML_SHAPETYPE,
};
pub use oleobject::{
    build_equation_object, build_object_from_payload, canonical_bytes, canonical_json,
    decode_compobj, decode_objinfo, decode_ole, encode_compobj, encode_compobj_default,
    encode_objinfo, encode_objinfo_default, encode_ole, is_formularly_object,
    new_equation_id, normalise_payload, parse_equation_object, probe_equation_object,
    render_baseline_pt, render_height_pt, render_width_pt, sniff_preview_kind,
    validate_payload, BuildOptions, CompObjInfo, EquationObjectError, FormularlyObject,
    ObjInfo, OleInfo, CLIPBOARD_FORMAT, CLSID, COMPOBJ_OS_VERSION, COMPOBJ_STREAM,
    COMPOBJ_UNICODE_MARKER, CORE_STREAMS, EQUATION_STREAM, FORMAT, FORMAT_VERSION,
    OBJINFO_STREAM, ODT_CF_BITMAP, ODT_CF_METAFILE, ODT_QUERIED_EMF, OLE_FLAGS_EMBEDDED,
    OLE_FLAG_LINKED, OLE_STREAM, OLE_VERSION, PREVIEW_STREAM, PROGID, USER_TYPE,
};

pub mod document;
pub mod protocol;
pub mod registry;
pub mod session;
pub mod spawn;
pub mod streams;
pub mod win;

pub use document::{DocumentError, EquationDocument};
pub use session::{EditOutcome, EditRequest, EditorHost};
pub use spawn::{spawn_background, BackgroundChild};
pub use streams::{StreamError, StreamSet};
