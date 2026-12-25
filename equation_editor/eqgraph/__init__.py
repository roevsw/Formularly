"""eqgraph: zero-dependency equation graphing and numeric analysis for MCP.

Public API
----------
``graph_equation(options)``
    Full pipeline returning SVG/PNG bytes and structured metadata.
``parse_options(arguments)``
    Validate/coerce an MCP argument dict.
``handle_graph_equation(arguments)``
    MCP ``tools/call`` handler for the ``graph_equation`` tool.
``GRAPH_EQUATION_TOOL``
    MCP tool definition (name, description, JSON Schema).
``serve_stdio()`` / ``dispatch(request)``
    Standalone JSON-RPC 2.0 stdio server and single-request dispatcher.
"""

from .errors import (
    EqGraphError,
    EquationError,
    EvaluationError,
    LatexError,
    ParseError,
    RenderError,
    ValidationError,
)
from .mcp import (
    GRAPH_EQUATION_TOOL,
    SERVER_NAME,
    SERVER_VERSION,
    cached_resources,
    dispatch,
    handle_graph_equation,
    make_http_server,
    serve_http,
    serve_stdio,
)
from .render import GraphOptions, GraphResult, graph_equation, parse_options
from .equations import CurveSpec, parse_curves, parse_curve_spec
from .analysis import (
    analyze_explicit,
    definite_integral,
    find_extrema,
    find_intersections,
    find_roots,
    horizontal_asymptotes,
    vertical_asymptotes,
)
from .viewport import Viewport, auto_viewport, format_tick, nice_step, nice_ticks
from .svg import render_svg
from .png import render_png, encode_png, decode_png
from .sampling import (
    sample_explicit,
    sample_parametric,
    sample_polar,
    simplify_polyline,
)
from .marching import sample_implicit

__version__ = SERVER_VERSION

__all__ = [
    "EqGraphError", "EquationError", "EvaluationError", "LatexError",
    "ParseError", "RenderError", "ValidationError",
    "GRAPH_EQUATION_TOOL", "SERVER_NAME", "SERVER_VERSION", "dispatch",
    "handle_graph_equation", "serve_stdio", "serve_http", "make_http_server",
    "cached_resources",
    "GraphOptions", "GraphResult", "graph_equation", "parse_options",
    "CurveSpec", "parse_curves", "parse_curve_spec",
    "analyze_explicit", "definite_integral", "find_extrema",
    "find_intersections", "find_roots", "horizontal_asymptotes",
    "vertical_asymptotes",
    "Viewport", "auto_viewport", "format_tick", "nice_step", "nice_ticks",
    "render_svg", "render_png", "encode_png", "decode_png",
    "sample_explicit", "sample_parametric", "sample_polar",
    "simplify_polyline", "sample_implicit",
    "__version__",
]
