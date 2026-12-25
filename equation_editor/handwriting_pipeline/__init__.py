"""Offline-first handwriting/OCR input pipeline for the WYSIWYG equation editor.

Public entry points::

    from handwriting_pipeline import convert, normalize_latex_tool, list_providers
    from handwriting_pipeline.pipeline import prepare_request
    from handwriting_pipeline.mcp_server import McpDispatcher, serve_stdio, make_http_server
"""
__version__ = "0.4.1.0"

from .errors import (InvalidInputError, LatexParseError, PipelineError,
                     ProviderNotFoundError, ProviderTimeoutError,
                     ProviderUnavailableError, RecognitionError,
                     UnsupportedInputError)
from .latex_ast import (from_openmath, openmath_to_latex, parse_latex,
                        parse_or_raise, to_latex, to_openmath, validate_latex)
from .models import Capabilities, Hypothesis, RecognitionRequest, RecognitionResult
from .normalize import normalize_latex, unicode_to_latex
from .pipeline import (convert, fingerprint_request, list_providers,
                       normalize_latex_tool, prepare_request)

__all__ = [
    "__version__", "convert", "prepare_request", "fingerprint_request", "list_providers",
    "normalize_latex_tool", "normalize_latex", "unicode_to_latex",
    "parse_latex", "parse_or_raise", "to_latex", "to_openmath",
    "from_openmath", "openmath_to_latex",
    "validate_latex", "Capabilities", "Hypothesis", "RecognitionRequest",
    "RecognitionResult", "PipelineError", "InvalidInputError",
    "LatexParseError", "ProviderNotFoundError", "ProviderTimeoutError",
    "ProviderUnavailableError", "RecognitionError", "UnsupportedInputError",
]
