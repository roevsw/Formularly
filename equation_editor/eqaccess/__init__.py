"""Formularly accessibility and MathML helpers.

Public entry points:

* :func:`eqaccess.mathml.to_mathml` / :func:`eqaccess.mathml.parse_mathml`
  convert between the Formularly equation AST and presentation MathML Core.
* :func:`eqaccess.speech.ast_to_speech`, :func:`eqaccess.speech.latex_to_speech`,
  :func:`eqaccess.speech.chem_speech`, :func:`eqaccess.speech.linear_text` and
  :func:`eqaccess.speech.alt_text` produce screen-reader and tooltip text.
* :mod:`eqaccess.a11y` builds OOXML picture attributes, SVG title/desc/ARIA
  and HTML wrappers for an equation.
* :mod:`eqaccess.audit` checks generated MathML, SVG, HTML and Office packages
  for missing names, roles and descriptions.
"""
from . import ast, mathml, speech, a11y

__version__ = "0.4.1.0"

from .ast import (  # noqa: F401
    AST_VERSION, canonical_json, create_math, normalize_math, normalize_node,
    to_plain_text, validate_ast,
)
from .mathml import (  # noqa: F401
    ANNOTATION_ENCODING, MATHML_NS, parse_mathml, to_mathml, to_mathml_document,
)
from .speech import (  # noqa: F401
    alt_text, ast_to_speech, chem_speech, latex_to_speech, linear_text, speak_math,
)
from .a11y import (  # noqa: F401
    accessible_name, html_attrs, html_equation, html_img_attrs, ooxml_alt,
    ooxml_name, ooxml_picture_attrs, picture_metadata, svg_a11y_attrs, svg_a11y_markup, svg_title_desc,
)

__all__ = [
    "ast", "mathml", "speech", "a11y", "__version__",
    "AST_VERSION", "canonical_json", "create_math", "normalize_math", "normalize_node",
    "to_plain_text", "validate_ast", "ANNOTATION_ENCODING", "MATHML_NS",
    "parse_mathml", "to_mathml", "to_mathml_document", "alt_text", "ast_to_speech",
    "chem_speech", "latex_to_speech", "linear_text", "speak_math", "accessible_name",
    "html_attrs", "html_equation", "html_img_attrs", "ooxml_alt", "ooxml_name",
    "ooxml_picture_attrs", "picture_metadata", "svg_a11y_attrs", "svg_a11y_markup", "svg_title_desc",
]
