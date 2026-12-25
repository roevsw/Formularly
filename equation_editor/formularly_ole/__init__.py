"""Formularly equation objects: compound files, payloads and OOXML embedding.

The package is pure standard library.  ``cfb`` implements the Compound
File Binary container; ``oleobject`` defines Formularly's embedded equation
object; ``embed`` registers objects and preview pictures in ``.docx`` and
``.pptx`` packages and builds the host anchor markup.
"""
from . import cfb  # noqa: F401
from . import embed  # noqa: F401
from .cfb import (CFBError, CompoundFile, DirEntry, Storage, clsid_from_str,  # noqa: F401
                  clsid_to_str, is_cfb, read_cfb, write_cfb)
from .oleobject import (CLSID, COMPOBJ_STREAM, EQUATION_STREAM, FORMAT, FORMAT_VERSION,  # noqa: F401
                        OBJINFO_STREAM, OLE_STREAM, PREVIEW_STREAM, PROGID,
                        CompObjInfo, EquationObjectError, FormularlyObject, ObjInfo,
                        OleInfo, build_equation_object, canonical_bytes, canonical_json,
                        decode_compobj, decode_objinfo, decode_ole, encode_compobj,
                        encode_objinfo, encode_ole, is_formularly_object,
                        new_equation_id, normalise_payload, parse_equation_object,
                        probe_equation_object, render_baseline_pt, render_height_pt,
                        render_width_pt, validate_payload)

__version__ = "0.4.1.0"

__all__ = [
    "cfb", "embed", "CFBError", "CompoundFile", "DirEntry", "Storage", "clsid_from_str",
    "clsid_to_str", "is_cfb", "read_cfb", "write_cfb",
    "CLSID", "COMPOBJ_STREAM", "EQUATION_STREAM", "FORMAT", "FORMAT_VERSION",
    "OBJINFO_STREAM", "OLE_STREAM", "PREVIEW_STREAM", "PROGID", "CompObjInfo",
    "EquationObjectError", "FormularlyObject", "ObjInfo", "OleInfo",
    "build_equation_object", "canonical_bytes", "canonical_json", "decode_compobj",
    "decode_objinfo", "decode_ole", "encode_compobj", "encode_objinfo", "encode_ole",
    "is_formularly_object", "new_equation_id", "normalise_payload",
    "parse_equation_object", "probe_equation_object", "render_baseline_pt",
    "render_height_pt", "render_width_pt", "validate_payload", "__version__",
]
