"""High-level graph_equation pipeline: parse -> sample -> analyze -> render."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from .analysis import (
    analyze_explicit,
    find_intersections,
)
from .equations import CurveSpec, parse_curves
from .errors import EqGraphError, EquationError, ValidationError
from .evaluator import compile_ast
from .marching import implicit_to_sampled, sample_implicit
from .png import render_png
from .sampling import (
    SampledCurve,
    Point,
    sample_explicit,
    sample_parametric,
    sample_polar,
    simplify_polyline,
)
from .scene import Marker, Scene, SeriesPlot, segment_is_closed
from .styles import get_theme
from .svg import render_svg
from .viewport import (
    Layout,
    Viewport,
    _expand_to_aspect,
    format_tick,
    make_layout,
    minor_ticks,
    nice_ticks,
    pad_range,
    robust_range,
)

_IDENT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_ALLOWED_KEYS = {
    "equation", "equations", "equation_type", "variable",
    "x_min", "x_max", "y_min", "y_max", "t_min", "t_max",
    "width", "height", "format", "title", "x_label", "y_label",
    "theme", "show_grid", "show_minor_grid", "show_features",
    "show_legend", "include_samples", "samples", "implicit_resolution",
    "equal_aspect", "analyze",
}


@dataclass
class GraphOptions:
    equation: Any
    equation_type: str = "auto"
    variable: str = "x"
    x_min: float | None = None
    x_max: float | None = None
    y_min: float | None = None
    y_max: float | None = None
    t_min: float | None = None
    t_max: float | None = None
    width: int = 640
    height: int = 480
    format: str = "svg"
    title: str | None = None
    x_label: str | None = "x"
    y_label: str | None = "y"
    theme: str = "light"
    show_grid: bool = True
    show_minor_grid: bool = True
    show_features: bool = False
    show_legend: bool | None = None
    include_samples: bool = False
    samples: int | None = None
    implicit_resolution: int = 161
    equal_aspect: bool | None = None
    analyze: bool = True

    def to_public_dict(self) -> dict:
        return {
            "equation_type": self.equation_type,
            "variable": self.variable,
            "x_min": self.x_min, "x_max": self.x_max,
            "y_min": self.y_min, "y_max": self.y_max,
            "t_min": self.t_min, "t_max": self.t_max,
            "width": self.width, "height": self.height,
            "format": self.format,
            "title": self.title, "x_label": self.x_label, "y_label": self.y_label,
            "theme": self.theme,
            "show_grid": self.show_grid, "show_minor_grid": self.show_minor_grid,
            "show_features": self.show_features, "show_legend": self.show_legend,
            "include_samples": self.include_samples, "samples": self.samples,
            "implicit_resolution": self.implicit_resolution,
            "equal_aspect": self.equal_aspect, "analyze": self.analyze,
        }


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def parse_options(args: dict[str, Any]) -> GraphOptions:
    """Validate and coerce an MCP/CLI argument dictionary into GraphOptions."""
    if not isinstance(args, dict):
        raise ValidationError("arguments must be an object")
    unknown = sorted(set(args) - _ALLOWED_KEYS)
    if unknown:
        raise ValidationError(f"unknown argument(s): {', '.join(unknown)}")
    eq = args.get("equation", args.get("equations"))
    if eq is None:
        raise ValidationError("missing required argument 'equation'")
    if isinstance(eq, str):
        if not eq.strip():
            raise ValidationError("'equation' must not be empty")
    elif isinstance(eq, (list, tuple)):
        if not eq:
            raise ValidationError("'equation' list must not be empty")
        for i, item in enumerate(eq):
            if not isinstance(item, (str, dict)) or (isinstance(item, str) and not item.strip()):
                raise ValidationError(f"'equation[{i}]' must be a non-empty string or object")
    elif isinstance(eq, dict):
        if not eq:
            raise ValidationError("'equation' object must not be empty")
    else:
        raise ValidationError("'equation' must be a string, list, or object")

    kind = args.get("equation_type", "auto")
    if not isinstance(kind, str) or kind.lower() not in {
        "auto", "explicit", "implicit", "parametric", "polar"
    }:
        raise ValidationError(
            "'equation_type' must be one of: auto, explicit, implicit, parametric, polar"
        )
    variable = args.get("variable", "x")
    if not isinstance(variable, str) or not _IDENT_RE.match(variable):
        raise ValidationError("'variable' must be a valid identifier")

    nums: dict[str, float | None] = {}
    for key in ("x_min", "x_max", "y_min", "y_max", "t_min", "t_max"):
        val = args.get(key)
        if val is None:
            nums[key] = None
        elif not _is_number(val):
            raise ValidationError(f"'{key}' must be a finite number")
        else:
            nums[key] = float(val)
    for lo_k, hi_k in (("x_min", "x_max"), ("y_min", "y_max"), ("t_min", "t_max")):
        lo, hi = nums[lo_k], nums[hi_k]
        if (lo is None) != (hi is None):
            raise ValidationError(f"'{lo_k}' and '{hi_k}' must be provided together")
        if lo is not None and hi is not None and hi <= lo:
            raise ValidationError(f"'{hi_k}' must be greater than '{lo_k}'")

    width = args.get("width", 640)
    height = args.get("height", 480)
    for name, val in (("width", width), ("height", height)):
        if isinstance(val, bool) or not isinstance(val, int):
            raise ValidationError(f"'{name}' must be an integer")
        if not (64 <= val <= 4096):
            raise ValidationError(f"'{name}' must be between 64 and 4096")
    fmt = args.get("format", "svg")
    if not isinstance(fmt, str) or fmt.lower() not in {"svg", "png", "both"}:
        raise ValidationError("'format' must be one of: svg, png, both")
    fmt = fmt.lower()

    theme = args.get("theme", "light")
    if not isinstance(theme, str) or theme.lower() not in {"light", "dark"}:
        raise ValidationError("'theme' must be 'light' or 'dark'")

    title = args.get("title")
    x_label = args.get("x_label", "x")
    y_label = args.get("y_label", "y")
    for key, val in (("title", title), ("x_label", x_label), ("y_label", y_label)):
        if val is not None and not isinstance(val, str):
            raise ValidationError(f"'{key}' must be a string or null")
        if isinstance(val, str) and len(val) > 200:
            raise ValidationError(f"'{key}' is too long (limit 200 chars)")

    def bool_arg(name: str, default: Any) -> Any:
        val = args.get(name, default)
        if val is None and default is None:
            return None
        if not isinstance(val, bool):
            raise ValidationError(f"'{name}' must be a boolean")
        return val

    show_grid = bool_arg("show_grid", True)
    show_minor_grid = bool_arg("show_minor_grid", True)
    show_features = bool_arg("show_features", False)
    show_legend = bool_arg("show_legend", None)
    include_samples = bool_arg("include_samples", False)
    equal_aspect = bool_arg("equal_aspect", None)
    analyze = bool_arg("analyze", True)

    samples = args.get("samples")
    if samples is not None:
        if isinstance(samples, bool) or not isinstance(samples, int) or not (16 <= samples <= 4096):
            raise ValidationError("'samples' must be an integer between 16 and 4096")
    implicit_resolution = args.get("implicit_resolution", 161)
    if (isinstance(implicit_resolution, bool) or not isinstance(implicit_resolution, int)
            or not (16 <= implicit_resolution <= 601)):
        raise ValidationError("'implicit_resolution' must be an integer between 16 and 601")

    return GraphOptions(
        equation=eq,
        equation_type=kind.lower(),
        variable=variable,
        x_min=nums["x_min"], x_max=nums["x_max"],
        y_min=nums["y_min"], y_max=nums["y_max"],
        t_min=nums["t_min"], t_max=nums["t_max"],
        width=width, height=height, format=fmt,
        title=title, x_label=x_label, y_label=y_label, theme=theme.lower(),
        show_grid=show_grid, show_minor_grid=show_minor_grid,
        show_features=show_features, show_legend=show_legend,
        include_samples=include_samples, samples=samples,
        implicit_resolution=implicit_resolution,
        equal_aspect=equal_aspect, analyze=analyze,
    )


@dataclass
class GraphResult:
    specs: list[CurveSpec]
    sampled: list[SampledCurve]
    analyses: list[dict]
    intersections: list[list[dict]]
    viewport: Viewport
    layout: Layout
    scene: Scene
    svg: str | None
    png: bytes | None
    metadata: dict
    warnings: list[str] = field(default_factory=list)


def _clean(v: Any, digits: int = 6) -> Any:
    if isinstance(v, float):
        if not math.isfinite(v):
            return None
        r = round(v, digits)
        return 0.0 if r == 0 else r
    if isinstance(v, list):
        return [_clean(x, digits) for x in v]
    if isinstance(v, tuple):
        return [_clean(x, digits) for x in v]
    if isinstance(v, dict):
        return {k: _clean(x, digits) for k, x in v.items()}
    return v


def _fmt_brief(v: float) -> str:
    if abs(v) >= 1e5 or (0 < abs(v) < 1e-3):
        return f"{v:.3g}"
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _spec_label(spec: CurveSpec) -> str:
    if spec.kind == "explicit":
        return spec.label
    return spec.label


def _default_legend_labels(specs: list[CurveSpec]) -> list[str]:
    labels = [_spec_label(s) for s in specs]
    if len(set(labels)) == len(labels):
        return labels
    # Disambiguate duplicates.
    seen: dict[str, int] = {}
    out: list[str] = []
    for lbl in labels:
        seen[lbl] = seen.get(lbl, 0) + 1
        out.append(lbl if seen[lbl] == 1 else f"{lbl} ({seen[lbl]})")
    return out


def graph_equation(options: GraphOptions | dict[str, Any]) -> GraphResult:
    """Run the complete graphing pipeline."""
    if isinstance(options, dict):
        options = parse_options(options)
    opts = options
    if isinstance(opts.equation, (list, tuple)):
        eq_spec = list(opts.equation)
    else:
        eq_spec = opts.equation
    specs = parse_curves(
        eq_spec,
        kind=opts.equation_type,
        variable=opts.variable,
        t_min=opts.t_min,
        t_max=opts.t_max,
    )
    if not specs:
        raise EquationError("no equations supplied")
    if len(specs) > 12:
        raise EquationError("too many equations (limit 12)")

    warnings: list[str] = []
    # Compile all specs first so syntax/variable errors surface early.
    compiled: list[dict[str, Any]] = []
    for spec in specs:
        try:
            entry: dict[str, Any] = {"spec": spec}
            if spec.kind == "explicit":
                fns = {k: compile_ast(ast, spec.variables) for k, ast in spec.asts.items()}
                entry["fns"] = fns
            elif spec.kind == "implicit":
                entry["fns"] = {k: compile_ast(ast, spec.variables) for k, ast in spec.asts.items()}
            elif spec.kind == "polar":
                entry["fns"] = {"r": compile_ast(spec.asts["r"], spec.variables)}
            elif spec.kind == "parametric":
                entry["fns"] = {k: compile_ast(ast, spec.variables) for k, ast in spec.asts.items()}
            compiled.append(entry)
        except EqGraphError:
            raise
        except Exception as exc:  # pragma: no cover - defensive
            raise EquationError(f"failed to compile equation: {exc}") from exc

    # ------------------------------------------------------------------
    # Decide the x sampling range.
    # ------------------------------------------------------------------
    kinds = {s.kind for s in specs}
    x_range_given = opts.x_min is not None and opts.x_max is not None
    y_range_given = opts.y_min is not None and opts.y_max is not None
    if x_range_given:
        xmin, xmax = float(opts.x_min), float(opts.x_max)
    elif "implicit" in kinds:
        xmin, xmax = -10.0, 10.0
    elif kinds <= {"parametric", "polar"}:
        xmin, xmax = -10.0, 10.0  # replaced from sampled bounds below
        xmin = xmax = None  # type: ignore[assignment]
    else:
        xmin, xmax = -10.0, 10.0

    sampled: list[SampledCurve] = []
    fn_by_index: list[dict[str, Any]] = []

    # Sample parametric/polar first when x range comes from their bounds.
    pre_sampled: dict[int, SampledCurve] = {}
    if xmin is None and xmax is None:
        for idx, entry in enumerate(compiled):
            spec = entry["spec"]
            if spec.kind in {"parametric", "polar"}:
                pre_sampled[idx] = _sample_noncartesian(entry, opts)
        xs_pre = [p[0] for c in pre_sampled.values() for seg in c.segments for p in seg]
        if xs_pre:
            xmin, xmax = pad_range(min(xs_pre), max(xs_pre), 0.08, include_zero=False)
        else:
            xmin, xmax = -10.0, 10.0

    xmin = float(xmin)  # type: ignore[arg-type]
    xmax = float(xmax)  # type: ignore[arg-type]

    # ------------------------------------------------------------------
    # Sample every curve.
    # ------------------------------------------------------------------
    for idx, entry in enumerate(compiled):
        spec: CurveSpec = entry["spec"]
        fns = entry["fns"]
        if spec.kind == "explicit":
            fn = fns.get("y") or next(iter(fns.values()))
            curve = sample_explicit(
                fn, xmin, xmax,
                label=spec.label,
                base_intervals=opts.samples if opts.samples is not None else 256,
            )
            fn_by_index.append({"y": fn})
        elif spec.kind == "implicit":
            fn = fns["F"]
            y_lo = opts.y_min if opts.y_min is not None else -10.0
            y_hi = opts.y_max if opts.y_max is not None else 10.0
            res = sample_implicit(
                fn, xmin, xmax, y_lo, y_hi,
                nx=opts.implicit_resolution,
            )
            curve = implicit_to_sampled(res, spec.label)
            fn_by_index.append({"F": fn})
        else:
            curve = pre_sampled.get(idx) or _sample_noncartesian(entry, opts)
            fn_by_index.append(dict(fns))
        if not curve.segments or curve.point_count() == 0:
            warnings.append(f"no finite points sampled for {spec.label!r} in the current view")
        sampled.append(curve)

    # ------------------------------------------------------------------
    # Compute the viewport.
    # ------------------------------------------------------------------
    # Pure-implicit plots auto-fit both axes to the discovered contour unless
    # the caller pinned them explicitly.
    if not x_range_given and kinds == {"implicit"}:
        xs_imp = [p[0] for c in sampled for seg in c.segments for p in seg]
        if xs_imp:
            span_x = max(xs_imp) - min(xs_imp)
            if 1e-6 * 20.0 < span_x < 0.98 * 20.0:
                xmin, xmax = pad_range(min(xs_imp), max(xs_imp), 0.10, include_zero=False)
    if y_range_given:
        ymin, ymax = float(opts.y_min), float(opts.y_max)
    else:
        ys = [p[1] for c in sampled for seg in c.segments for p in seg]
        if kinds == {"implicit"} and ys:
            span_y = max(ys) - min(ys)
            extract_span = 20.0
            if 1e-6 * extract_span < span_y < 0.98 * extract_span:
                ymin, ymax = pad_range(min(ys), max(ys), 0.10, include_zero=False)
            else:
                ymin, ymax = -10.0, 10.0
        else:
            rr = robust_range(ys)
            if rr is None:
                ymin, ymax = -10.0, 10.0
            else:
                ymin, ymax = pad_range(rr[0], rr[1], 0.08)
    if opts.equal_aspect is None:
        equal_aspect = bool(kinds & {"implicit", "parametric", "polar"})
    else:
        equal_aspect = bool(opts.equal_aspect)

    # Pixel aspect ratio of the plot area (title presence affects top margin).
    dummy_vp = Viewport(xmin, xmax, ymin, ymax)
    has_title = bool(opts.title)
    layout_probe = make_layout(
        opts.width, opts.height, dummy_vp,
        title=has_title,
        x_label=bool(opts.x_label),
        y_label=bool(opts.y_label),
    )
    if equal_aspect:
        xmin, xmax, ymin, ymax = _expand_to_aspect(
            xmin, xmax, ymin, ymax, layout_probe.pixel_aspect
        )
    viewport = Viewport(xmin, xmax, ymin, ymax)
    layout = make_layout(
        opts.width, opts.height, viewport,
        title=has_title,
        x_label=bool(opts.x_label),
        y_label=bool(opts.y_label),
    )

    # ------------------------------------------------------------------
    # Numeric analysis (explicit curves).
    # ------------------------------------------------------------------
    analyses: list[dict] = [{} for _ in specs]
    if opts.analyze:
        for i, curve in enumerate(sampled):
            if curve.kind == "explicit" and "y" in fn_by_index[i]:
                analyses[i] = analyze_explicit(
                    fn_by_index[i]["y"], viewport.xmin, viewport.xmax,
                    discontinuities=curve.discontinuities,
                    samples=opts.samples if opts.samples is not None else 320,
                )
            elif curve.kind == "implicit":
                b = curve.bounds()
                analyses[i] = {
                    "closed_loops": curve.closed_loops,
                    "bounds": None if b is None else list(b),
                }
            elif curve.kind in {"parametric", "polar"}:
                b = curve.bounds()
                analyses[i] = {
                    "closed_loops": curve.closed_loops,
                    "bounds": None if b is None else list(b),
                }

    # Pairwise intersections among explicit curves.
    intersections: list[list[dict]] = []
    explicit_indices = [i for i, c in enumerate(sampled) if c.kind == "explicit" and "y" in fn_by_index[i]]
    for ai in range(len(explicit_indices)):
        for bi in range(ai + 1, len(explicit_indices)):
            i, j = explicit_indices[ai], explicit_indices[bi]
            pts = find_intersections(
                fn_by_index[i]["y"], fn_by_index[j]["y"],
                viewport.xmin, viewport.xmax,
                samples=opts.samples if opts.samples is not None else 320,
            )
            intersections.append([
                {"series": [i, j], "x": p["x"], "y": p["y"]} for p in pts
            ])

    # ------------------------------------------------------------------
    # Build the renderer-neutral scene.
    # ------------------------------------------------------------------
    theme = get_theme(opts.theme)
    simplify_tol = 0.12 * max(
        viewport.xspan / max(layout.plot_width, 1.0),
        viewport.yspan / max(layout.plot_height, 1.0),
    )
    series_list: list[SeriesPlot] = []
    labels = _default_legend_labels(specs)
    total_drawn = 0
    for i, curve in enumerate(sampled):
        raw_count = curve.point_count()
        segments_out: list[list[Point]] = []
        closed_flags: list[bool] = []
        for seg in curve.segments:
            if len(seg) <= 2:
                simp = list(seg)
            else:
                simp = simplify_polyline(seg, simplify_tol)
                if len(simp) < 2:
                    simp = [seg[0], seg[-1]]
            is_closed = len(seg) >= 4 and segment_is_closed(seg, eps=1e-9)
            if is_closed and simp and simp[0] != simp[-1]:
                simp.append(simp[0])
            segments_out.append(simp)
            closed_flags.append(is_closed)
        drawn = sum(len(s) for s in segments_out)
        total_drawn += drawn
        series_list.append(SeriesPlot(
            label=labels[i],
            kind=curve.kind,
            color=theme.series[i % len(theme.series)],
            segments=segments_out,
            closed=closed_flags,
            point_count_raw=raw_count,
            point_count_drawn=drawn,
        ))

    # Ticks.
    target_x = 8 if opts.width >= 420 else 5
    target_y = 6 if opts.height >= 360 else 4
    xt_vals, xstep = nice_ticks(viewport.xmin, viewport.xmax, target=target_x)
    yt_vals, ystep = nice_ticks(viewport.ymin, viewport.ymax, target=target_y)
    x_ticks = [(v, format_tick(v, xstep)) for v in xt_vals]
    y_ticks = [(v, format_tick(v, ystep)) for v in yt_vals]
    x_minor = minor_ticks(viewport.xmin, viewport.xmax, xstep, 5) if opts.show_minor_grid else []
    y_minor = minor_ticks(viewport.ymin, viewport.ymax, ystep, 5) if opts.show_minor_grid else []

    # Feature overlays.
    markers: list[Marker] = []
    vlines: list[float] = []
    hlines: list[float] = []
    if opts.show_features:
        for i, an in enumerate(analyses):
            label = labels[i]
            for r in an.get("roots", []) or []:
                if viewport.xmin <= r <= viewport.xmax:
                    yv = _eval_single(fn_by_index[i].get("y"), r)
                    if yv is not None and viewport.ymin <= yv <= viewport.ymax:
                        markers.append(Marker(r, yv, "root", f"root of {label} at x = {_fmt_brief(r)}"))
            for ex in an.get("extrema", []) or []:
                if viewport.xmin <= ex["x"] <= viewport.xmax and viewport.ymin <= ex["y"] <= viewport.ymax:
                    markers.append(Marker(
                        ex["x"], ex["y"], ex["kind"],
                        f"{ex['kind']} of {label} at ({_fmt_brief(ex['x'])}, {_fmt_brief(ex['y'])})",
                    ))
            for xa in an.get("vertical_asymptotes", []) or []:
                vlines.append(xa)
            for ha in an.get("horizontal_asymptotes", []) or []:
                hlines.append(ha["y"])
        for group in intersections:
            for p in group:
                if viewport.xmin <= p["x"] <= viewport.xmax and viewport.ymin <= p["y"] <= viewport.ymax:
                    markers.append(Marker(
                        p["x"], p["y"], "intersection",
                        f"intersection at ({_fmt_brief(p['x'])}, {_fmt_brief(p['y'])})",
                    ))

    show_legend = (len(specs) > 1) if opts.show_legend is None else opts.show_legend
    description = _make_description(specs, viewport)
    metadata = _build_metadata(
        opts, specs, sampled, analyses, intersections, viewport,
        series_list, warnings, total_drawn, layout,
    )
    scene = Scene(
        width=opts.width,
        height=opts.height,
        layout=layout,
        theme=theme,
        title=opts.title,
        x_label=opts.x_label,
        y_label=opts.y_label,
        series=series_list,
        markers=markers,
        vlines=_merge_close(vlines, 1e-6 * max(1.0, viewport.xspan)),
        hlines=_merge_close(hlines, 1e-4 * max(1.0, abs(viewport.ymin), abs(viewport.ymax))),
        x_ticks=x_ticks,
        y_ticks=y_ticks,
        x_minor=x_minor,
        y_minor=y_minor,
        show_grid=opts.show_grid,
        show_minor_grid=opts.show_minor_grid,
        show_legend=show_legend,
        description=description,
        metadata=metadata,
    )

    svg_out: str | None = None
    png_out: bytes | None = None
    if opts.format in {"svg", "both"}:
        svg_out = render_svg(scene)
    if opts.format in {"png", "both"}:
        png_out = render_png(scene)

    return GraphResult(
        specs=specs,
        sampled=sampled,
        analyses=analyses,
        intersections=intersections,
        viewport=viewport,
        layout=layout,
        scene=scene,
        svg=svg_out,
        png=png_out,
        metadata=metadata,
        warnings=warnings,
    )


def _merge_close(values: list[float], tol: float) -> list[float]:
    vals = sorted(v for v in values if math.isfinite(v))
    if not vals:
        return []
    out = [vals[0]]
    for v in vals[1:]:
        if v - out[-1] > tol:
            out.append(v)
    return [0.0 if abs(v) < 1e-12 else v for v in out]


def _eval_single(fn, x: float) -> float | None:
    if fn is None:
        return None
    try:
        v = float(fn(x))
    except (ValueError, OverflowError, ZeroDivisionError):
        return None
    return v if math.isfinite(v) else None


def _sample_noncartesian(entry: dict[str, Any], opts: GraphOptions) -> SampledCurve:
    spec: CurveSpec = entry["spec"]
    fns = entry["fns"]
    t0 = spec.param_min if spec.param_min is not None else 0.0
    t1 = spec.param_max if spec.param_max is not None else 2.0 * math.pi
    if opts.t_min is not None and opts.t_max is not None:
        t0, t1 = float(opts.t_min), float(opts.t_max)
    if t1 <= t0:
        raise EquationError("t_max must be greater than t_min")
    base = opts.samples if opts.samples is not None else 512
    if spec.kind == "parametric":
        return sample_parametric(
            fns["x"], fns["y"], t0, t1,
            label=spec.label, base_intervals=base,
        )
    if spec.kind == "polar":
        return sample_polar(
            fns["r"], t0, t1,
            label=spec.label, base_intervals=base,
        )
    raise EquationError(f"cannot sample equation kind '{spec.kind}'")  # pragma: no cover


def _make_description(specs: list[CurveSpec], vp: Viewport) -> str:
    labels = ", ".join(s.label for s in specs[:4])
    if len(specs) > 4:
        labels += f" (+{len(specs) - 4} more)"
    return (
        f"Graph of {labels} on x in [{_fmt_brief(vp.xmin)}, {_fmt_brief(vp.xmax)}], "
        f"y in [{_fmt_brief(vp.ymin)}, {_fmt_brief(vp.ymax)}]"
    )


def _build_metadata(
    opts: GraphOptions,
    specs: list[CurveSpec],
    sampled: list[SampledCurve],
    analyses: list[dict],
    intersections: list[list[dict]],
    viewport: Viewport,
    series_list: list[SeriesPlot],
    warnings: list[str],
    total_drawn: int,
    layout: Layout,
) -> dict:
    series_meta = []
    for i, (spec, curve, sp) in enumerate(zip(specs, sampled, series_list)):
        item: dict[str, Any] = {
            "index": i,
            "equation": spec.label,
            "kind": spec.kind,
            "variables": list(spec.variables),
            "expressions": dict(spec.expressions),
            "color": sp.color,
            "segments": len(curve.segments),
            "points_sampled": curve.point_count(),
            "points_drawn": sp.point_count_drawn,
            "closed_loops": curve.closed_loops,
            "discontinuities": _clean(curve.discontinuities),
            "domain_gaps": _clean(curve.domain_gaps),
            "eval_count": curve.eval_count,
            "analysis": _clean(analyses[i]),
        }
        if spec.kind in {"parametric", "polar"}:
            item["param_var"] = spec.param_var
            item["param_min"] = _clean(spec.param_min)
            item["param_max"] = _clean(spec.param_max)
        if opts.include_samples:
            item["sample_segments"] = [
                [[_clean(x, 5), _clean(y, 5)] for x, y in seg] for seg in curve.segments
            ]
        series_meta.append(item)

    flat_inter: list[dict] = []
    for group in intersections:
        for p in group:
            flat_inter.append({
                "series": p["series"],
                "x": _clean(p["x"]),
                "y": _clean(p["y"]),
            })
    return {
        "tool": "graph_equation",
        "version": "1.0",
        "equations": [s.to_dict() for s in specs],
        "options": opts.to_public_dict(),
        "viewport": _clean(viewport.to_dict()),
        "plot_area_px": {
            "left": layout.left,
            "top": layout.top,
            "width": layout.plot_width,
            "height": layout.plot_height,
        },
        "series": series_meta,
        "intersections": flat_inter,
        "warnings": warnings,
        "total_points_drawn": total_drawn,
        "formats": [f for f, present in (
            ("svg", opts.format in {"svg", "both"}),
            ("png", opts.format in {"png", "both"}),
        ) if present],
    }
