"""Error types for the handwriting/OCR input pipeline.

Every error carries a stable machine-readable ``code`` so that JSON-RPC and HTTP
adapters can map failures deterministically without string matching.
"""
from __future__ import annotations

from typing import Any, Dict, Optional


class PipelineError(Exception):
    """Base class for all expected pipeline failures."""

    code = "internal_error"
    jsonrpc_code = -32603
    http_status = 500

    def __init__(self, message: str, *, details: Optional[Dict[str, Any]] = None,
                 code: Optional[str] = None) -> None:
        super().__init__(message)
        self.message = message
        self.details: Dict[str, Any] = details or {}
        if code:
            self.code = code

    def to_dict(self, *, include_trace: bool = False) -> Dict[str, Any]:
        out: Dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            out["details"] = self.details
        return out

    def __str__(self) -> str:  # pragma: no cover - trivial
        if self.details:
            return f"{self.code}: {self.message} ({self.details})"
        return f"{self.code}: {self.message}"


class InvalidInputError(PipelineError):
    code = "invalid_input"
    jsonrpc_code = -32602
    http_status = 400


class UnsupportedInputError(PipelineError):
    code = "unsupported_input"
    jsonrpc_code = -32602
    http_status = 415


class PayloadTooLargeError(PipelineError):
    code = "payload_too_large"
    jsonrpc_code = -32602
    http_status = 413


class LimitExceededError(PipelineError):
    code = "limit_exceeded"
    jsonrpc_code = -32602
    http_status = 400


class ProviderNotFoundError(PipelineError):
    code = "provider_not_found"
    jsonrpc_code = -32602
    http_status = 404


class ProviderUnavailableError(PipelineError):
    code = "provider_unavailable"
    jsonrpc_code = -32001
    http_status = 503


class ProviderTimeoutError(PipelineError):
    code = "provider_timeout"
    jsonrpc_code = -32002
    http_status = 504


class RecognitionError(PipelineError):
    code = "recognition_failed"
    jsonrpc_code = -32003
    http_status = 422


class LatexParseError(PipelineError):
    code = "latex_parse_error"
    jsonrpc_code = -32602
    http_status = 400

    def __init__(self, message: str, *, position: Optional[int] = None,
                 details: Optional[Dict[str, Any]] = None) -> None:
        d = dict(details or {})
        if position is not None:
            d["position"] = position
        super().__init__(message, details=d)


class ProtocolError(PipelineError):
    code = "protocol_error"
    jsonrpc_code = -32600
    http_status = 400


class MethodNotFoundError(PipelineError):
    code = "method_not_found"
    jsonrpc_code = -32601
    http_status = 404


class ToolNotFoundError(MethodNotFoundError):
    code = "tool_not_found"
    jsonrpc_code = -32602
