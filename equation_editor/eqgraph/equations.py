"""Parsing of equation strings into typed curve specifications.

Accepted inputs (plain infix or LaTeX-lite):

* ``x^2 - 4``            -> explicit ``y = x^2 - 4``
* ``y = x^2`` / ``f(x) = x^2`` -> explicit
* ``x^2 + y^2 = 25``     -> implicit ``F(x, y) = 0``
* ``x = 2`` / ``y = 3``  -> implicit (renders vertical/horizontal lines)
* ``r = 2*cos(theta)``   -> polar
* ``x = cos(t), y = sin(t)`` -> parametric (also ``;`` separator)
* multiple curves separated by newlines or ``;`` (when not parametric)
* a list of the above, or a dict with explicit ``type``/``x``/``y``/``r`` fields
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Sequence

from .errors import EquationError, ParseError
from .parser import Node, normalize_text, parse_expression, variables_of

DEFAULT_T_RANGE = (0.0, 2.0 * math.pi)
_FUNC_LHS_RE = re.compile(r"^[A-Za-z_]\w*\s*\(\s*[A-Za-z_]\w*\s*\)$")
_IDENT_RE = re.compile(r"^[A-Za-z_]\w*$")


@dataclass
class CurveSpec:
    """A parsed curve or family of curves."""

    kind: str  # 'explicit' | 'implicit' | 'parametric' | 'polar'
    source: str
    label: str
    normalized: str
    expressions: dict[str, str]
    variables: tuple[str, ...]
    asts: dict[str, Node] = field(default_factory=dict)
    param_var: str | None = None
    param_min: float | None = None
    param_max: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        out = {
            "kind": self.kind,
            "source": self.source,
            "label": self.label,
            "normalized": self.normalized,
            "expressions": dict(self.expressions),
            "variables": list(self.variables),
        }
        if self.param_var is not None:
            out["param_var"] = self.param_var
            out["param_min"] = self.param_min
            out["param_max"] = self.param_max
        return out


# --------------------------------------------------------------------------
# Splitting helpers
# --------------------------------------------------------------------------
def _depths(s: str) -> list[int]:
    """Return nesting depth per character (parens, brackets, braces, |...|)."""
    depths = [0] * len(s)
    paren = bracket = brace = 0
    bars = 0
    for i, ch in enumerate(s):
        if ch == "(":
            paren += 1
        elif ch == ")":
            paren = max(0, paren - 1)
        elif ch == "[":
            bracket += 1
        elif ch == "]":
            bracket = max(0, bracket - 1)
        elif ch == "{":
            brace += 1
        elif ch == "}":
            brace = max(0, brace - 1)
        elif ch == "|":
            # Bars toggle; only meaningful in expression context.
            bars ^= 1
        depths[i] = paren + bracket + brace + bars
    return depths


def _split_top_level(s: str, separators: str) -> list[str]:
    depths = _depths(s)
    parts: list[str] = []
    start = 0
    for i, ch in enumerate(s):
        if ch in separators and depths[i] == 0:
            parts.append(s[start:i])
            start = i + 1
    parts.append(s[start:])
    return [p.strip() for p in parts if p.strip()]


def _split_equals(s: str) -> tuple[str, str] | None:
    """Split at the single top-level '='; return None if there is no '='."""
    depths = _depths(s)
    positions = [i for i, ch in enumerate(s) if ch == "=" and depths[i] == 0]
    if not positions:
        return None
    if len(positions) > 1:
        raise EquationError("equation contains more than one '='")
    i = positions[0]
    left = s[:i].strip()
    right = s[i + 1:].strip()
    if s[i:i + 2] == "==" or (i > 0 and s[i - 1] in "<>!=") or (
        i + 1 < len(s) and s[i + 1] == "="
    ):
        raise EquationError("use a single '=' in an equation")
    if not left or not right:
        raise EquationError("equation has an empty side")
    return left, right


def _vars_of_text(expr: str) -> set[str]:
    """Variables used in a normalized expression string."""
    node = parse_expression(expr, None)
    return variables_of(node)


# --------------------------------------------------------------------------
# Spec constructors
# --------------------------------------------------------------------------
def _explicit(expr: str, source: str, variable: str, y_name: str = "y") -> CurveSpec:
    ast = parse_expression(expr, (variable,))
    used = variables_of(ast)
    if y_name in used and y_name != variable:
        raise EquationError(
            f"explicit expression may not reference '{y_name}'", code="equation_error"
        )
    label = f"{y_name} = {expr}"
    return CurveSpec(
        kind="explicit",
        source=source,
        label=label,
        normalized=expr,
        expressions={y_name: expr},
        variables=(variable,),
        asts={y_name: ast},
    )


def _implicit(lhs: str, rhs: str, source: str, variables: tuple[str, str]) -> CurveSpec:
    xv, yv = variables
    expr = f"({lhs}) - ({rhs})" if rhs != "0" else lhs
    # Parse as a single expression over both variables.
    ast = parse_expression(expr, variables)
    used = variables_of(ast)
    label = f"{lhs} = {rhs}"
    return CurveSpec(
        kind="implicit",
        source=source,
        label=label,
        normalized=expr,
        expressions={"F": expr},
        variables=(xv, yv),
        asts={"F": ast},
    )


def _polar(lhs: str, rhs: str, source: str, theta_name: str = "theta") -> CurveSpec:
    ast = parse_expression(rhs, (theta_name,))
    return CurveSpec(
        kind="polar",
        source=source,
        label=f"{lhs} = {rhs}",
        normalized=rhs,
        expressions={"r": rhs},
        variables=(theta_name,),
        asts={"r": ast},
        param_var=theta_name,
        param_min=DEFAULT_T_RANGE[0],
        param_max=DEFAULT_T_RANGE[1],
    )


def _parametric(
    x_expr: str,
    y_expr: str,
    source: str,
    t_name: str = "t",
    t_min: float | None = None,
    t_max: float | None = None,
) -> CurveSpec:
    ast_x = parse_expression(x_expr, (t_name,))
    ast_y = parse_expression(y_expr, (t_name,))
    lo = DEFAULT_T_RANGE[0] if t_min is None else float(t_min)
    hi = DEFAULT_T_RANGE[1] if t_max is None else float(t_max)
    if not (math.isfinite(lo) and math.isfinite(hi)):
        raise EquationError("parametric range bounds must be finite")
    if hi <= lo:
        raise EquationError("parametric t_max must be greater than t_min")
    return CurveSpec(
        kind="parametric",
        source=source,
        label=f"x = {x_expr}, y = {y_expr}",
        normalized=f"x = {x_expr}, y = {y_expr}",
        expressions={"x": x_expr, "y": y_expr},
        variables=(t_name,),
        asts={"x": ast_x, "y": ast_y},
        param_var=t_name,
        param_min=lo,
        param_max=hi,
    )


def _lhs_name(lhs: str) -> str | None:
    """Return a plain identifier LHS, or None for f(x)-style or complex LHS."""
    lhs = lhs.strip()
    if _FUNC_LHS_RE.match(lhs):
        m = re.search(r"\(\s*([A-Za-z_]\w*)\s*\)\s*$", lhs)
        return "__func__" if m else None
    if _IDENT_RE.match(lhs):
        return lhs
    return None


def parse_curve_spec(
    text: str,
    *,
    kind: str = "auto",
    variable: str = "x",
    t_min: float | None = None,
    t_max: float | None = None,
) -> CurveSpec:
    """Parse one curve equation string into a :class:`CurveSpec`."""
    if not isinstance(text, str):
        raise EquationError("equation must be a string")
    source = text.strip()
    if not source:
        raise EquationError("empty equation")
    try:
        normalized = normalize_text(source)
    except ParseError as exc:
        raise EquationError(f"invalid equation: {exc}") from exc
    parts = _split_equals(normalized)
    kind = (kind or "auto").lower()
    if kind not in {"auto", "explicit", "implicit", "parametric", "polar"}:
        raise EquationError(f"unsupported equation type '{kind}'")

    if parts is None:
        if kind in {"auto", "explicit"}:
            return _explicit(normalized, source, variable)
        if kind == "polar":
            theta = "theta"
            spec = _polar("r", normalized, source, theta)
            spec.param_min = DEFAULT_T_RANGE[0] if t_min is None else float(t_min)
            spec.param_max = DEFAULT_T_RANGE[1] if t_max is None else float(t_max)
            return spec
        raise EquationError(f"{kind} equation requires an '=' sign")

    lhs, rhs = parts
    lhs_name = _lhs_name(lhs)

    if kind == "polar" or (kind == "auto" and lhs_name == "r" and _vars_of_text(rhs) <= {"theta"}):
        theta = "theta"
        spec = _polar(lhs, rhs, source, theta)
        spec.param_min = DEFAULT_T_RANGE[0] if t_min is None else float(t_min)
        spec.param_max = DEFAULT_T_RANGE[1] if t_max is None else float(t_max)
        if spec.param_max <= spec.param_min:
            raise EquationError("t_max must be greater than t_min")
        return spec

    if kind == "auto" and lhs_name in {"y"}:
        used = _vars_of_text(rhs)
        if "y" not in used:
            return _explicit(rhs, source, variable)

    if kind == "explicit" or (kind == "auto" and lhs_name == "__func__"):
        return _explicit(rhs, source, variable)

    if kind == "parametric":
        # Single string cannot carry both x(t) and y(t); give a useful error.
        raise EquationError(
            "parametric curves need both 'x = ...' and 'y = ...' separated by ',' or ';'"
        )

    # Everything else is an implicit relation F(x, y) = 0.
    if kind == "auto" and lhs_name not in {"y", None} and lhs_name not in {"x"}:
        # e.g. "z = x + y" is still an implicit relation in x,y if z is the
        # dependent variable; parse as lhs - rhs.
        pass
    return _implicit(lhs, rhs, source, ("x", "y"))


# --------------------------------------------------------------------------
# Multi-curve / parametric detection
# --------------------------------------------------------------------------
def _try_parametric_pair(pieces: list[str], source: str, t_min, t_max) -> CurveSpec | None:
    if len(pieces) != 2:
        return None
    parsed: dict[str, str] = {}
    for piece in pieces:
        eq = _split_equals(piece)
        if eq is None:
            return None
        lhs, rhs = eq
        if lhs not in {"x", "y"}:
            return None
        parsed[lhs] = rhs
    if set(parsed) != {"x", "y"}:
        return None
    try:
        xvars = _vars_of_text(parsed["x"])
        yvars = _vars_of_text(parsed["y"])
    except ParseError:
        return None
    used = xvars | yvars
    if used <= {"t"}:
        t_name = "t"
    elif used <= {"theta"}:
        t_name = "theta"
    else:
        return None
    return _parametric(parsed["x"], parsed["y"], source, t_name, t_min, t_max)


def parse_curves(
    spec: Any,
    *,
    kind: str = "auto",
    variable: str = "x",
    t_min: float | None = None,
    t_max: float | None = None,
) -> list[CurveSpec]:
    """Parse a user-supplied equation specification into curve specs.

    ``spec`` may be a string, a list of strings/dicts, or a dict.
    """
    if isinstance(spec, dict):
        return _parse_dict_spec(spec, t_min=t_min, t_max=t_max)
    if isinstance(spec, (list, tuple)):
        if not spec:
            raise EquationError("no equations supplied")
        out: list[CurveSpec] = []
        for item in spec:
            if isinstance(item, dict):
                out.extend(_parse_dict_spec(item, t_min=t_min, t_max=t_max))
            else:
                out.extend(
                    parse_curves(
                        item, kind=kind, variable=variable, t_min=t_min, t_max=t_max
                    )
                )
        return out
    if not isinstance(spec, str):
        raise EquationError("equation must be a string, list, or object")
    raw = spec.strip()
    if not raw:
        raise EquationError("empty equation")

    # Try parametric pair first (handles "x=cos(t), y=sin(t)" / ';' / newline).
    for seps in (",", ";", "\n"):
        pieces = _split_top_level(raw, seps)
        if len(pieces) == 2:
            # Only treat commas as pair separators when neither side has a
            # bare comma from function args (top-level split already handles).
            cand = _try_parametric_pair(pieces, raw, t_min, t_max)
            if cand is not None:
                return [cand]
            if seps in ";\n":
                # Multiple independent equations separated by ; or newline.
                return [
                    parse_curve_spec(
                        p, kind=kind, variable=variable, t_min=t_min, t_max=t_max
                    )
                    for p in pieces
                ]
        elif len(pieces) > 2 and seps in ";\n":
            return [
                parse_curve_spec(
                    p, kind=kind, variable=variable, t_min=t_min, t_max=t_max
                )
                for p in _split_top_level(raw, ";\n")
            ]
    return [
        parse_curve_spec(raw, kind=kind, variable=variable, t_min=t_min, t_max=t_max)
    ]


def _parse_dict_spec(d: dict, *, t_min=None, t_max=None) -> list[CurveSpec]:
    if not isinstance(d, dict):
        raise EquationError("curve object must be a mapping")
    if "equation" in d and "kind" not in d and "type" not in d:
        return parse_curves(
            d["equation"],
            kind=d.get("equation_type", "auto"),
            variable=d.get("variable", "x"),
            t_min=d.get("t_min", t_min),
            t_max=d.get("t_max", t_max),
        )
    kind = str(d.get("type", d.get("kind", "auto"))).lower()
    lo = d.get("t_min", t_min)
    hi = d.get("t_max", t_max)
    if kind == "parametric" or ("x" in d and "y" in d and kind in {"auto", "parametric"}):
        if "x" not in d or "y" not in d:
            raise EquationError("parametric curve object needs 'x' and 'y' expressions")
        t_name = d.get("param_var", "t")
        x_expr = normalize_text(str(d["x"]))
        y_expr = normalize_text(str(d["y"]))
        return [_parametric(x_expr, y_expr, f"x = {x_expr}, y = {y_expr}", t_name, lo, hi)]
    if kind == "polar" or ("r" in d and "theta" in str(d.get("r", ""))):
        if "r" not in d:
            raise EquationError("polar curve object needs an 'r' expression")
        r_expr = normalize_text(str(d["r"]))
        spec = _polar("r", r_expr, f"r = {r_expr}", "theta")
        spec.param_min = DEFAULT_T_RANGE[0] if lo is None else float(lo)
        spec.param_max = DEFAULT_T_RANGE[1] if hi is None else float(hi)
        if spec.param_max <= spec.param_min:
            raise EquationError("t_max must be greater than t_min")
        return [spec]
    if "equation" in d:
        return parse_curves(
            d["equation"],
            kind=d.get("equation_type", kind),
            variable=d.get("variable", "x"),
            t_min=lo,
            t_max=hi,
        )
    if "expression" in d:
        expr = normalize_text(str(d["expression"]))
        return [_explicit(expr, expr, str(d.get("variable", "x")))]
    raise EquationError("curve object must contain 'equation', 'expression', 'x'/'y', or 'r'")
