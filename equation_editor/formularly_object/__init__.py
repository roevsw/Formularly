"""Formularly equation object format: canonical payload, carriers and validation.

Public surface:

    from formularly_object import EquationObject, derive_render, validate_payload
    from formularly_object import validate_package, scan_package
    from formularly_object import embed_png_payload, embed_svg_payload, build_store_xml

The payload is one JSON document.  It travels inside the picture Formularly
draws (PNG text chunk, SVG metadata), inside the embedded OLE stream and in
the package's customXml store.  ``validate_package`` checks a ``.docx`` or
``.pptx`` end to end and reports every disagreement with a stable code.
"""
from . import constants  # noqa: F401
from .ast_schema import ast_stats, validate_ast  # noqa: F401
from .canonical import (CanonicalJSONError, ast_hash, canonical_bytes,  # noqa: F401
                        canonical_json, format_hash, format_projection,
                        payload_hash, semantic_hash, semantic_projection,
                        sha256_hex)
from .model import (EquationObject, adopt_live, derive_render,  # noqa: F401
                    is_valid_id, new_equation_id, normalise_render,
                    parse_timestamp, reconcile, render_derivations,
                    retarget_copy, round_half_up, utcnow,
                    validate_numbering, validate_payload, validate_render)
from .report import Issue, ValidationReport  # noqa: F401
from .anchors import (anchor_numbers, baseline_half_points,  # noqa: F401
                      bookmark_for, cell_text_width_twips, expected_anchor,
                      format_pt, parse_bookmark, parse_shape_name, parse_tag,
                      pt_to_emu, pt_to_twips, shape_name, tab_positions,
                      tag_for, text_width_twips, twips_to_emu, vml_style)
from .containers import (PayloadError, StoreData, blob_has_progid,  # noqa: F401
                         build_item_props_xml, build_store_xml,
                         embed_png_payload, embed_svg_payload,
                         extract_png_payload, extract_svg_payload,
                         find_payload_blobs, inspect_png, inspect_svg,
                         iter_png_chunks, parse_item_props_xml,
                         parse_payload_bytes, parse_store_xml, png_size,
                         png_text_chunks, svg_size_pt)
from .package import (AnchorInfo, PackageReport, PayloadHit,  # noqa: F401
                      payloads_in_package, scan_package, validate_package)
from .parts import (PackagePlan, PartRequirement,  # noqa: F401
                    RelationshipRequirement, plan_package_parts)

__version__ = "0.4.1.0"
