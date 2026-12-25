"""Lossless Formularly equation pictures: vector SVG, payload-bearing PNG.

Public API:
    render_picture / picture_from_record / rerender_picture -> EquationPicture
    PicturePayload, RenderMetrics, canonical_json, validate_payload_dict
    encode_rgba_png, parse_png, decode_rgba, read_png_text
    payload_from_png, payload_from_svg, payload_from_bytes
    scan_package, reconcile_package
"""
from .schema import (  # noqa: F401
    EMU_PER_PT,
    HALFPOINTS_PER_PT,
    PICTURE_FORMAT,
    PICTURE_VERSION,
    PNG_KEYWORD,
    PNG_METRICS_KEYWORD,
    PNG_SOFTWARE_KEYWORD,
    SCHEMA_ID,
    SVG_METADATA_ID,
    TWIPS_PER_PT,
    PayloadError,
    PicturePayload,
    RenderMetrics,
    canonical_json,
    canonical_json_bytes,
    compute_ast_hash,
    compute_payload_hash,
    new_equation_id,
    payload_to_record,
    record_to_payload_dict,
    round_half_up,
    round_metric,
    seal_payload,
    validate_payload_dict,
)
from .pngcodec import (  # noqa: F401
    PNG_SIGNATURE,
    PNGError,
    decode_rgba,
    encode_rgba_png,
    parse_png,
    png_text_map,
    read_png_text,
)
from .picture import (  # noqa: F401
    EquationPicture,
    FORMULARLY_VERSION,
    picture_from_record,
    render_ast_picture,
    render_latex_picture,
    render_mathml_picture,
    render_omml_picture,
    render_picture,
    rerender_picture,
)
from .svg import payload_from_svg, svg_from_box, svg_size_pt  # noqa: F401
from .embed import embed_payload_in_png, embed_payload_in_svg  # noqa: F401
from .extract import (  # noqa: F401
    FoundPicture,
    PackageScan,
    Reconciliation,
    ReconciliationEntry,
    has_payload,
    parse_customxml_equations,
    payload_from_bytes,
    payload_from_png,
    reconcile_package,
    reconcile_scan,
    scan_package,
)
