"""Exception hierarchy for eqgraph.

Every error carries a machine-readable ``code`` and an optional 1-based
``position`` in the input string so MCP handlers can report precise diagnostics.
"""

from __future__ import annotations


class EqGraphError(Exception):
    """Base class for all package errors."""

    code = "eqgraph_error"

    def __init__(self, message: str, *, code: str | None = None, position: int | None = None):
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        self.position = position

    def to_dict(self) -> dict:
        out = {"code": self.code, "message": self.message}
        if self.position is not None:
            out["position"] = self.position
        return out

    def __str__(self) -> str:  # pragma: no cover - trivial
        if self.position is not None:
            return f"{self.message} (at position {self.position})"
        return self.message


class ParseError(EqGraphError):
    code = "parse_error"


class LatexError(EqGraphError):
    code = "latex_error"


class EvaluationError(EqGraphError):
    code = "evaluation_error"


class EquationError(EqGraphError):
    code = "equation_error"


class ValidationError(EqGraphError):
    code = "validation_error"


class RenderError(EqGraphError):
    code = "render_error"
