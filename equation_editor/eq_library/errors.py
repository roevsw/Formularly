"""Error types for the equation library.

Each error carries the HTTP status and a short machine-readable code so the
store, the CLI and the HTTP API report the same failures the same way.
"""
from __future__ import annotations

from typing import Any, Dict, Optional


class LibraryError(Exception):
    code = "library_error"
    status = 400

    def __init__(
        self,
        message: str,
        *,
        code: Optional[str] = None,
        status: Optional[int] = None,
        extra: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status is not None:
            self.status = status
        self.extra: Dict[str, Any] = dict(extra or {})

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "ok": False,
            "error": self.message,
            "code": self.code,
        }
        payload.update(self.extra)
        return payload


class InvalidId(LibraryError):
    code = "invalid_id"
    status = 400


class InvalidEquation(LibraryError):
    code = "invalid_equation"
    status = 400


class NotFound(LibraryError):
    code = "not_found"
    status = 404


class InvalidRevision(NotFound):
    code = "revision_not_found"
    status = 404


class Conflict(LibraryError):
    code = "conflict"
    status = 409


class PreconditionRequired(LibraryError):
    code = "precondition_required"
    status = 428


class PreconditionFailed(LibraryError):
    code = "precondition_failed"
    status = 412


class LeaseHeld(LibraryError):
    code = "lease_held"
    status = 423


class LeaseInvalid(LibraryError):
    code = "lease_invalid"
    status = 409
