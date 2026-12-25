#!/usr/bin/env python3
"""Build the Word/PowerPoint own-equation fixtures.

The fixtures exercise Formularly's own equation objects in a .docx and a
.pptx package:

* inline, display, numbered display and cross-referenced equations;
* chemistry, an integral, a matrix and a labelled arrow;
* single-equation .eqe files and formularly:// link examples.

Every equation is a Formularly object: a vector EMF picture carrying the
canonical JSON payload in a comment record, an embedded compound file with
the same payload, and a mirror record in the package's customXml store.
No Word equation markup (OMML) and no content controls are written.

Usage:
    python3 tests/fixtures/word-powerpoint/generate.py

The output is deterministic: fixed ids, revisions and timestamps, sorted zip
entries and fixed entry timestamps.  Requires the repository's JavaScript
engine (node) for LaTeX parsing and the built native `formularly` executable
(`FORMULARLY_BIN` or a Cargo target folder) for the equation pictures.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as _xml_escape

HERE = Path(__file__).resolve().parent


def find_root() -> Path:
    for base in (HERE, *HERE.parents):
        if (base / "app" / "js" / "core" / "latex.js").is_file() and (base / "equation_editor" / "eqpic").is_dir():
            return base
    raise SystemExit("cannot find the repository root above %s" % HERE)


ROOT = find_root()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from equation_editor.formularly_object import (  # noqa: E402
    EquationObject, build_item_props_xml, build_store_xml, canonical_json,
)
from equation_editor.formularly_object import constants as C  # noqa: E402
from equation_editor.formularly_object.model import derive_render, round_half_up  # noqa: E402
from equation_editor.formularly_ole import cfb as ole_cfb  # noqa: E402
from equation_editor.formularly_ole import oleobject as ole  # noqa: E402

NOW = "2026-01-02T03:04:05Z"
ZIP_TIME = (2026, 1, 2, 3, 4, 6)
VERSION = "0.4.1.0"
GENERATOR = "Formularly " + VERSION
CONTENT_WIDTH_TWIPS = 8640  # 12240 - 1800 - 1800, the template page
SECT_PR = (
    '<w:sectPr w:rsidR="00FC693F" w:rsidRPr="0006063C" w:rsidSect="00034616">'
    '<w:pgSz w:w="12240" w:h="15840"/>'
    '<w:pgMar w:top="1440" w:right="1800" w:bottom="1440" w:left="1800" '
    'w:header="720" w:footer="720" w:gutter="0"/>'
    '<w:cols w:space="720"/><w:docGrid w:linePitch="360"/></w:sectPr>'
)

QUADRATIC = r"x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}"
GAUSSIAN = r"\int_{-\infty}^{\infty} e^{-x^2}\,dx = \sqrt{\pi}"
BASEL = r"\sum_{n=1}^{\infty}\frac{1}{n^2} = \frac{\pi^2}{6}"
MATRIX = (r"A = \begin{pmatrix} 1 & 2 & 3 \\ 4 & 5 & 6 \\ 7 & 8 & 9 \end{pmatrix}, "
          r"\quad \det(A) = 0")
CHEMISTRY = r"\ce{2H2 + O2 ->[ignition] 2H2O}"
ARROW = r"\overset{\text{ignition}}{\longrightarrow}"

# Fixed equation identities.  Every id is eq_ plus twelve Crockford base32
# characters (no I, L, O or U).
DOCX_EQUATIONS = [
    {
        "name": "quadratic-inline", "id": "eq_S9YAXP4K3B23", "rev": 1, "kind": "inline",
        "latex": QUADRATIC, "title": "Quadratic formula",
        "description": "The roots of a x^2 + b x + c = 0",
    },
    {
        "name": "gaussian-integral", "id": "eq_NFVEZ9KG1D22", "rev": 1, "kind": "display",
        "latex": GAUSSIAN, "title": "Gaussian integral",
        "description": "The Gaussian integral equals the square root of pi",
    },
    {
        "name": "basel-sum", "id": "eq_REJY7PG2YEYB", "rev": 2, "kind": "display",
        "latex": BASEL, "title": "Basel problem",
        "description": "The sum of the inverse squares of the natural numbers",
        "number": 1,
    },
    {
        "name": "matrix-determinant", "id": "eq_MPAVWF2SZ3CW", "rev": 3, "kind": "display",
        "latex": MATRIX, "title": "Matrix determinant",
        "description": "A singular three by three matrix and its determinant",
        "number": 2,
    },
    {
        "name": "water-synthesis", "id": "eq_231E2P3MQE12", "rev": 1, "kind": "display",
        "latex": CHEMISTRY, "title": "Water synthesis",
        "description": "Hydrogen and oxygen form water over ignition",
    },
    {
        "name": "arrow-ignition", "id": "eq_AR0WF4BE1XYZ", "rev": 1, "kind": "display",
        "latex": ARROW, "title": "Labelled arrow",
        "description": "A right arrow with ignition written above it",
    },
]

PPTX_EQUATIONS = [
    {
        "name": "quadratic-display", "id": "eq_58TZT64EJSJ5", "rev": 2, "kind": "display",
        "latex": QUADRATIC, "title": "Quadratic formula",
        "description": "The roots of a x^2 + b x + c = 0",
    },
    {
        "name": "gaussian-integral", "id": "eq_2G9A4K7MPQ3R", "rev": 1, "kind": "display",
        "latex": GAUSSIAN, "title": "Gaussian integral",
        "description": "The Gaussian integral equals the square root of pi",
    },
    {
        "name": "basel-sum", "id": "eq_8B3N5T7WZQ2S", "rev": 2, "kind": "display",
        "latex": BASEL, "title": "Basel problem",
        "description": "The sum of the inverse squares of the natural numbers",
        "number": 1,
    },
    {
        "name": "matrix-determinant", "id": "eq_6M4T8W2XZQ9A", "rev": 3, "kind": "display",
        "latex": MATRIX, "title": "Matrix determinant",
        "description": "A singular three by three matrix and its determinant",
        "number": 2,
    },
    {
        "name": "water-synthesis", "id": "eq_3C7H9J2KQX4B", "rev": 1, "kind": "display",
        "latex": CHEMISTRY, "title": "Water synthesis",
        "description": "Hydrogen and oxygen form water over ignition",
    },
    {
        "name": "arrow-ignition", "id": "eq_5A8R3W7NQX2D", "rev": 1, "kind": "display",
        "latex": ARROW, "title": "Labelled arrow",
        "description": "A right arrow with ignition written above it",
    },
]

EQE_EQUATIONS = [
    {
        "name": "quadratic-formula", "id": "eq_3E7KQ2M9XW4A", "latex": QUADRATIC,
        "title": "Quadratic formula", "description": "The roots of a x^2 + b x + c = 0",
    },
    {
        "name": "gaussian-integral", "id": "eq_7G4N2P8RVX5C", "latex": GAUSSIAN,
        "title": "Gaussian integral", "description": "The Gaussian integral equals the square root of pi",
    },
    {
        "name": "matrix-determinant", "id": "eq_9M2T6W4BZQ3D", "latex": MATRIX,
        "title": "Matrix determinant", "description": "A singular three by three matrix and its determinant",
    },
    {
        "name": "water-synthesis", "id": "eq_5C8H3J7KQX2E", "latex": CHEMISTRY,
        "title": "Water synthesis", "description": "Hydrogen and oxygen form water over ignition",
    },
    {
        "name": "arrow-ignition", "id": "eq_6A4R2W8NQX9F", "latex": ARROW,
        "title": "Labelled arrow", "description": "A right arrow with ignition written above it",
    },
]


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def xml_escape(text: object) -> str:
    return _xml_escape(str(text), {'"': "&quot;"})


def find_node() -> str:
    env = os.environ.get("NODE")
    if env and Path(env).exists():
        return env
    found = shutil.which("node")
    if found:
        return found
    for candidate in (
        Path.home() / ".local" / "node" / "bin" / "node",
        Path.home() / ".local" / "node" / "bin" / "node.exe",
        Path.home() / "node" / "bin" / "node",
    ):
        if candidate.exists():
            return str(candidate)
    raise SystemExit("node is required to parse LaTeX with the JavaScript engine")


def parse_latex(defs: list[dict]) -> dict[str, dict]:
    """Parse every LaTeX source with the repository's JavaScript engine."""
    node = find_node()
    with tempfile.TemporaryDirectory() as tmp:
        helper = Path(tmp) / "dump_ast.mjs"
        latex_js = (ROOT / "app" / "js" / "core" / "latex.js").as_uri()
        ast_js = (ROOT / "app" / "js" / "core" / "ast.js").as_uri()
        helper.write_text(
            "import { parseLatex, toLatex } from %s;\n"
            "import { toPlainText } from %s;\n"
            "const defs = JSON.parse(process.argv[2]);\n"
            "const out = {};\n"
            "for (const d of defs) {\n"
            "  const parsed = parseLatex(d.latex, { style: d.kind });\n"
            "  out[d.name] = { ast: parsed.doc, latex: toLatex(parsed.doc),\n"
            "                  text: toPlainText(parsed.doc), warnings: parsed.warnings };\n"
            "}\n"
            "process.stdout.write(JSON.stringify(out));\n" % (json.dumps(latex_js), json.dumps(ast_js)),
            encoding="utf-8",
        )
        proc = subprocess.run(
            [node, str(helper), json.dumps(defs)],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT), check=True,
        )
    parsed = json.loads(proc.stdout)
    for name, info in parsed.items():
        if info.get("warnings"):
            raise SystemExit("LaTeX for %s parsed with warnings: %s" % (name, info["warnings"]))
    return parsed


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_PRODUCT_CACHE: dict[str, dict] = {}


def find_formularly() -> str:
    """Locate the native `formularly` executable that renders the pictures."""
    names = ["formularly.exe", "formularly"] if os.name == "nt" else ["formularly"]
    candidates: list[Path] = []
    env_bin = os.environ.get("FORMULARLY_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    target_dir = os.environ.get("CARGO_TARGET_DIR")
    bases = [Path(target_dir)] if target_dir else []
    bases.extend([ROOT / "target", ROOT / "native" / "target"])
    for base in bases:
        for profile in ("release", "debug"):
            for name in names:
                candidates.append(base / profile / name)
    located = shutil.which("formularly")
    if located:
        candidates.append(Path(located))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise SystemExit(
        "the native formularly executable is needed to render the fixture pictures; "
        "build it with `cargo build --release -p formularly-cli` or set FORMULARLY_BIN"
    )


def product_picture(latex: str) -> dict:
    """Render one equation with the native writer: EMF bytes and point metrics."""
    cached = _PRODUCT_CACHE.get(latex)
    if cached is not None:
        return cached
    binary = find_formularly()
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "equation.docx"
        proc = subprocess.run(
            [binary, "export", "--format", "docx", "--latex", latex,
             "--fontsize", "12", "--color", "#000000", "--out", str(out), "--json"],
            capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT),
        )
        if proc.returncode != 0:
            raise SystemExit("formularly export failed for %s: %s" % (latex, proc.stderr or proc.stdout))
        report = json.loads(proc.stdout)
        render = report["validation"]["own_equations"][0]["render"]
        with zipfile.ZipFile(out) as zf:
            media = [n for n in zf.namelist() if n.startswith("word/media/") and n.endswith(".emf")]
            if len(media) != 1:
                raise SystemExit("expected one EMF picture for %s, found %d" % (latex, len(media)))
            emf = zf.read(media[0])
    result = {
        "width_pt": float(render["width_pt"]),
        "height_pt": float(render["height_pt"]),
        "depth_pt": float(render["depth_pt"]),
        "emf": emf,
    }
    _PRODUCT_CACHE[latex] = result
    return result


def rewrite_emf_comment(emf: bytes, payload_bytes: bytes, baseline_16ths: int) -> bytes:
    """Replace the payload and baseline in the native EMF's Formularly comment record.

    The comment layout is the one the picture crate writes: the ASCII signature
    ``Formularly``, a NUL, the baseline as a little-endian 16-bit count of
    1/16 pt, then the canonical JSON payload.  The record size and the EMF
    header's total size are updated for the new payload.
    """
    header_size = struct.unpack_from("<I", emf, 4)[0]
    records: list[bytes] = []
    pos = header_size
    found = False
    while pos + 8 <= len(emf):
        rec_type, rec_size = struct.unpack_from("<II", emf, pos)
        if rec_size < 8 or pos + rec_size > len(emf):
            raise SystemExit("malformed EMF record at offset %d" % pos)
        record = emf[pos:pos + rec_size]
        if rec_type == 70 and record[12:23] == b"Formularly\x00":
            comment = b"Formularly\x00" + struct.pack("<H", int(baseline_16ths)) + payload_bytes
            comment += b"\x00" * ((-len(comment)) % 4)
            record = struct.pack("<II", 70, 12 + len(comment)) + struct.pack("<I", len(comment)) + comment
            found = True
        records.append(record)
        pos += rec_size
    if not found:
        raise SystemExit("the native EMF has no Formularly comment record")
    data = bytearray(emf[:header_size] + b"".join(records))
    struct.pack_into("<I", data, 48, len(data))
    return bytes(data)


# ---------------------------------------------------------------------------
# EMF writer: SVG outlines -> EMF records + Formularly comment payload
# ---------------------------------------------------------------------------

EMR_HEADER = 1
EMR_SETWINDOWEXTEX = 9
EMR_SETWINDOWORGEX = 10
EMR_SETVIEWPORTEXTEX = 11
EMR_SETVIEWPORTORGEX = 12
EMR_EOF = 14
EMR_SETMAPMODE = 17
EMR_SETPOLYFILLMODE = 19
EMR_MOVETOEX = 27
EMR_SELECTOBJECT = 37
EMR_CREATEPEN = 38
EMR_CREATEBRUSHINDIRECT = 39
EMR_LINETO = 54
EMR_BEGINPATH = 59
EMR_ENDPATH = 60
EMR_CLOSEFIGURE = 61
EMR_FILLPATH = 62
EMR_STROKEPATH = 64
EMR_COMMENT = 70
EMR_STROKEANDFILLPATH = 63

MM_ANISOTROPIC = 8
WINDING = 2
PS_SOLID = 0
PS_NULL = 5
BS_SOLID = 0
BS_NULL = 1


def _emf_record(typ: int, body: bytes) -> bytes:
    return struct.pack("<II", typ, 8 + len(body)) + body


def _colorref(color: str | None) -> int | None:
    if not color or color in ("none", "transparent"):
        return None
    value = color.strip()
    if value.startswith("#"):
        value = value[1:]
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) != 6:
        return 0
    r, g, b = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    return r | (g << 8) | (b << 16)


_TRANSFORM_RE = re.compile(r"(translate|scale)\(\s*([^)]*)\)")


def _parse_transform(text: str | None) -> tuple[float, float, float, float]:
    tx = ty = 0.0
    sx = sy = 1.0
    if not text:
        return tx, ty, sx, sy
    for kind, args in _TRANSFORM_RE.findall(text):
        nums = [float(x) for x in re.split(r"[\s,]+", args.strip()) if x]
        if kind == "translate":
            tx = nums[0] if nums else 0.0
            ty = nums[1] if len(nums) > 1 else 0.0
        elif kind == "scale":
            sx = nums[0] if nums else 1.0
            sy = nums[1] if len(nums) > 1 else sx
    return tx, ty, sx, sy


_TOKEN_RE = re.compile(r"([MmLlHhVvQqTtCcSsZz])|(-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")


def _flatten_quad(p0, c, p1, out, tol=0.08):
    chord = math.dist(p0, c) + math.dist(c, p1)
    steps = max(4, min(32, int(math.ceil(chord / max(tol, 1e-6)))))
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = mt * mt * p0[0] + 2 * mt * t * c[0] + t * t * p1[0]
        y = mt * mt * p0[1] + 2 * mt * t * c[1] + t * t * p1[1]
        out.append((x, y))


def _flatten_cubic(p0, c1, c2, p1, out, tol=0.08):
    chord = math.dist(p0, c1) + math.dist(c1, c2) + math.dist(c2, p1)
    steps = max(6, min(40, int(math.ceil(chord / max(tol, 1e-6)))))
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = (mt ** 3) * p0[0] + 3 * mt * mt * t * c1[0] + 3 * mt * t * t * c2[0] + t ** 3 * p1[0]
        y = (mt ** 3) * p0[1] + 3 * mt * mt * t * c1[1] + 3 * mt * t * t * c2[1] + t ** 3 * p1[1]
        out.append((x, y))


def _parse_path(d: str, tx: float, ty: float, sx: float, sy: float) -> list[list[tuple[float, float]]]:
    """Parse an SVG path into contours in target coordinates."""

    def point(x, y):
        return (x * sx + tx, y * sy + ty)

    tokens = []
    for cmd, num in _TOKEN_RE.findall(d or ""):
        if cmd:
            tokens.append(("cmd", cmd))
        elif num:
            tokens.append(("num", float(num)))
    contours: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    i = 0
    cmd = None
    while i < len(tokens):
        kind, value = tokens[i]
        if kind == "cmd":
            cmd = value
            i += 1
            if cmd in ("Z", "z"):
                if current:
                    contours.append(current)
                    current = []
                cur = start
                continue
        if cmd is None:
            raise ValueError("path data starts with a number")
        rel = cmd.islower()
        up = cmd.upper()
        if up == "M":
            x, y = tokens[i][1], tokens[i + 1][1]
            i += 2
            if rel:
                x, y = cur[0] + x, cur[1] + y
            if current:
                contours.append(current)
            cur = (x, y)
            start = cur
            current = [point(*cur)]
            cmd = "l" if rel else "L"
        elif up == "L":
            x, y = tokens[i][1], tokens[i + 1][1]
            i += 2
            if rel:
                x, y = cur[0] + x, cur[1] + y
            cur = (x, y)
            current.append(point(*cur))
        elif up == "H":
            x = tokens[i][1]
            i += 1
            if rel:
                x = cur[0] + x
            cur = (x, cur[1])
            current.append(point(*cur))
        elif up == "V":
            y = tokens[i][1]
            i += 1
            if rel:
                y = cur[1] + y
            cur = (cur[0], y)
            current.append(point(*cur))
        elif up == "Q":
            cx, cy, x, y = (tokens[i + k][1] for k in range(4))
            i += 4
            if rel:
                cx, cy, x, y = cur[0] + cx, cur[1] + cy, cur[0] + x, cur[1] + y
            p0 = point(*cur)
            c = point(cx, cy)
            p1 = point(x, y)
            _flatten_quad(p0, c, p1, current)
            cur = (x, y)
        elif up == "T":
            x, y = tokens[i][1], tokens[i + 1][1]
            i += 2
            if rel:
                x, y = cur[0] + x, cur[1] + y
            cur = (x, y)
            current.append(point(*cur))
        elif up == "C":
            c1x, c1y, c2x, c2y, x, y = (tokens[i + k][1] for k in range(6))
            i += 6
            if rel:
                c1x, c1y, c2x, c2y, x, y = (cur[0] + c1x, cur[1] + c1y, cur[0] + c2x,
                                             cur[1] + c2y, cur[0] + x, cur[1] + y)
            _flatten_cubic(point(*cur), point(c1x, c1y), point(c2x, c2y), point(x, y), current)
            cur = (x, y)
        elif up == "S":
            c2x, c2y, x, y = (tokens[i + k][1] for k in range(4))
            i += 4
            if rel:
                c2x, c2y, x, y = cur[0] + c2x, cur[1] + c2y, cur[0] + x, cur[1] + y
            cur = (x, y)
            current.append(point(*cur))
        else:
            raise ValueError("unsupported SVG path command %r" % cmd)
    if current:
        contours.append(current)
    return [c for c in contours if len(c) >= 2]


def build_emf(svg_bytes: bytes, width_pt: float, height_pt: float,
              payload_bytes: bytes, baseline_16ths: int) -> bytes:
    """Write an EMF (Enhanced Metafile) with the equation outlines and payload."""
    root = ET.fromstring(svg_bytes)
    scale = 100.0  # logical unit = 0.01 pt
    w_log = max(1, round_half_up(width_pt * scale))
    h_log = max(1, round_half_up(height_pt * scale))
    w_dev = max(1, round_half_up(width_pt / 72.0 * 96.0))
    h_dev = max(1, round_half_up(height_pt / 72.0 * 96.0))
    frame_w = max(1, round_half_up(width_pt * 2540.0 / 72.0))
    frame_h = max(1, round_half_up(height_pt * 2540.0 / 72.0))

    records: list[bytes] = []
    handle_count = 0
    brushes: dict[int, int] = {}
    pens: dict[tuple[int, int], int] = {}

    def new_handle() -> int:
        nonlocal handle_count
        handle_count += 1
        return handle_count

    def ensure_brush(color: int) -> int:
        if color not in brushes:
            idx = new_handle()
            brushes[color] = idx
            records.append(_emf_record(EMR_CREATEBRUSHINDIRECT,
                                       struct.pack("<IIII", idx, BS_SOLID, color, 0)))
        return brushes[color]

    def ensure_pen(color: int, width: int) -> int:
        key = (color, width)
        if key not in pens:
            idx = new_handle()
            pens[key] = idx
            records.append(_emf_record(EMR_CREATEPEN,
                                       struct.pack("<IIIii", idx, PS_SOLID, width, 0, color)))
        return pens[key]

    # A null brush and a null pen so unfilled/unstroked paths stay empty.
    null_brush = new_handle()
    records.append(_emf_record(EMR_CREATEBRUSHINDIRECT,
                               struct.pack("<IIII", null_brush, BS_NULL, 0, 0)))
    null_pen = new_handle()
    records.append(_emf_record(EMR_CREATEPEN,
                               struct.pack("<IIIii", null_pen, PS_NULL, 1, 0, 0)))

    records.append(_emf_record(EMR_SETMAPMODE, struct.pack("<I", MM_ANISOTROPIC)))
    records.append(_emf_record(EMR_SETWINDOWEXTEX, struct.pack("<ii", w_log, h_log)))
    records.append(_emf_record(EMR_SETVIEWPORTEXTEX, struct.pack("<ii", w_dev, h_dev)))
    records.append(_emf_record(EMR_SETWINDOWORGEX, struct.pack("<ii", 0, 0)))
    records.append(_emf_record(EMR_SETVIEWPORTORGEX, struct.pack("<ii", 0, 0)))
    records.append(_emf_record(EMR_SETPOLYFILLMODE, struct.pack("<I", WINDING)))

    def emit_path(contours: list[list[tuple[float, float]]], fill: str | None,
                  stroke: str | None, stroke_width: float) -> None:
        fill_color = _colorref(fill)
        stroke_color = _colorref(stroke)
        if fill_color is None and stroke_color is None:
            return
        if not any(contours):
            return
        if fill_color is not None:
            records.append(_emf_record(EMR_SELECTOBJECT, struct.pack("<I", ensure_brush(fill_color))))
        else:
            records.append(_emf_record(EMR_SELECTOBJECT, struct.pack("<I", null_brush)))
        if stroke_color is not None:
            width = max(1, round_half_up(stroke_width * scale))
            records.append(_emf_record(EMR_SELECTOBJECT,
                                       struct.pack("<I", ensure_pen(stroke_color, width))))
        else:
            records.append(_emf_record(EMR_SELECTOBJECT, struct.pack("<I", null_pen)))
        records.append(_emf_record(EMR_BEGINPATH, b""))
        xs: list[int] = []
        ys: list[int] = []
        for contour in contours:
            first = contour[0]
            fx, fy = round_half_up(first[0] * scale), round_half_up(first[1] * scale)
            records.append(_emf_record(EMR_MOVETOEX, struct.pack("<ii", fx, fy)))
            xs.append(fx)
            ys.append(fy)
            for (x, y) in contour[1:]:
                ix, iy = round_half_up(x * scale), round_half_up(y * scale)
                records.append(_emf_record(EMR_LINETO, struct.pack("<ii", ix, iy)))
                xs.append(ix)
                ys.append(iy)
            records.append(_emf_record(EMR_CLOSEFIGURE, b""))
        records.append(_emf_record(EMR_ENDPATH, b""))
        bounds = struct.pack("<iiii", min(xs), min(ys), max(xs), max(ys))
        if fill_color is not None and stroke_color is not None:
            records.append(_emf_record(EMR_STROKEANDFILLPATH, bounds))
        elif fill_color is not None:
            records.append(_emf_record(EMR_FILLPATH, bounds))
        else:
            records.append(_emf_record(EMR_STROKEPATH, bounds))

    def walk(el: ET.Element, inherited_fill: str | None, inherited_stroke: str | None,
             inherited_width: float) -> None:
        tag = el.tag.rsplit("}", 1)[-1]
        fill = el.get("fill", inherited_fill)
        stroke = el.get("stroke", inherited_stroke)
        try:
            width = float(el.get("stroke-width", inherited_width))
        except (TypeError, ValueError):
            width = inherited_width
        if tag in ("svg", "g"):
            for child in el:
                if isinstance(child.tag, str):
                    walk(child, fill, stroke, width)
            return
        if fill in ("none", "transparent") and stroke in (None, "none"):
            return
        if tag == "path":
            tx, ty, sx, sy = _parse_transform(el.get("transform"))
            contours = _parse_path(el.get("d", ""), tx, ty, sx, sy)
            emit_path(contours, fill, stroke, width or 1.0)
        elif tag == "rect":
            tx, ty, sx, sy = _parse_transform(el.get("transform"))
            x = float(el.get("x", "0"))
            y = float(el.get("y", "0"))
            w = float(el.get("width", "0"))
            h = float(el.get("height", "0"))
            if w <= 0 or h <= 0:
                return
            pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
            contours = [[(px * sx + tx, py * sy + ty) for px, py in pts]]
            emit_path(contours, fill, stroke, width or 1.0)
        elif tag in ("title", "desc", "metadata", "defs", "style"):
            return
        else:
            for child in el:
                if isinstance(child.tag, str):
                    walk(child, fill, stroke, width)

    walk(root, "#000000", "none", 1.0)

    # Formularly comment record: marker, baseline in 1/16 pt, JSON payload.
    comment = (b"Formularly\x00" + struct.pack("<H", int(baseline_16ths))
               + struct.pack("<I", len(payload_bytes)) + payload_bytes)
    comment += b"\x00" * ((-len(comment)) % 4)
    records.append(_emf_record(EMR_COMMENT, struct.pack("<I", len(comment)) + comment))

    eof = struct.pack("<IIIII", EMR_EOF, 20, 0, 16, 20)
    records.append(eof)

    description = "Formularly equation".encode("utf-16-le")
    description_chars = len(description) // 2
    description += b"\x00" * ((-len(description)) % 4)
    n_records = 1 + len(records)
    total_size = 88 + len(description) + sum(len(r) for r in records)
    header = struct.pack("<II", EMR_HEADER, 88 + len(description))
    header += struct.pack("<iiii", 0, 0, w_dev, h_dev)
    header += struct.pack("<iiii", 0, 0, frame_w, frame_h)
    header += struct.pack("<I", 0x464D4520)  # " EMF"
    header += struct.pack("<I", 0x00010000)  # version
    header += struct.pack("<I", total_size)
    header += struct.pack("<I", n_records)
    header += struct.pack("<H", handle_count + 1)
    header += struct.pack("<H", 0)
    header += struct.pack("<I", description_chars)
    header += struct.pack("<I", 88)
    header += struct.pack("<I", 0)
    header += struct.pack("<ii", 1920, 1080)
    header += struct.pack("<ii", 508, 286)
    data = header + description + b"".join(records)
    if len(data) != total_size:
        raise AssertionError("EMF size mismatch")
    return data


# ---------------------------------------------------------------------------
# Equation payloads, EMF and compound files
# ---------------------------------------------------------------------------

def build_equation(defn: dict, parsed: dict, host: str) -> dict:
    """Build the canonical payload, EMF preview and compound file for one equation."""
    eq_id = defn["id"]
    rev = int(defn["rev"])
    kind = defn["kind"]
    info = parsed[defn["name"]]
    media_part = C.media_part_name(host, eq_id, "emf")
    numbering = None
    if defn.get("number"):
        numbering = {
            "enabled": True,
            "seq_name": "Equation",
            "template": "({n})",
            "bookmark": C.NUMBER_BOOKMARK_PREFIX + eq_id[3:],
            "value": int(defn["number"]),
        }
    picture = product_picture(info["latex"])
    alt = ""
    metadata = {"title": defn["title"], "description": defn["description"], "lang": "en"}
    render = derive_render(
        picture["width_pt"], picture["height_pt"], picture["depth_pt"],
        font_size_pt=12.0, dpi=600, color="#000000", media={"emf": media_part},
    )
    obj = EquationObject.build(
        info["ast"], id=eq_id, rev=rev, kind=kind, source="editor",
        latex=info["latex"], render=render, numbering=numbering, metadata=metadata,
        created=NOW, updated=NOW,
    )
    payload = obj.to_payload()
    payload_bytes = canonical_json(payload).encode("utf-8")
    baseline_16ths = round_half_up(float(render["depth_pt"]) * 16)
    emf = rewrite_emf_comment(picture["emf"], payload_bytes, baseline_16ths)
    clsid_raw = ole._clsid_bytes(ole.CLSID)
    root = ole_cfb.Storage(name="Root Entry", clsid=clsid_raw)
    root.children[ole.COMPOBJ_STREAM] = ole.encode_compobj(
        progid=ole.PROGID, clsid=ole.CLSID, user_type=ole.USER_TYPE,
        clipboard_format=ole.CLIPBOARD_FORMAT,
    )
    root.children[ole.OLE_STREAM] = ole.encode_ole(embedded=True)
    root.children[ole.OBJINFO_STREAM] = ole.encode_objinfo(cf=ole.ODT_CF_METAFILE)
    root.children[ole.EQUATION_STREAM] = payload_bytes
    root.children[ole.PREVIEW_STREAM] = emf
    cfb_bytes = ole_cfb.write_cfb(root, version=3, root_clsid=clsid_raw)
    return {
        "defn": defn, "id": eq_id, "rev": rev, "kind": kind,
        "payload": payload, "payload_bytes": payload_bytes,
        "render": render, "emf": emf, "cfb": cfb_bytes,
        "media_part": media_part,
        "ole_part": C.embedding_part_name(host, eq_id),
        "alt": alt or defn["title"],
    }


# ---------------------------------------------------------------------------
# OPC package helpers
# ---------------------------------------------------------------------------

def read_template(name: str) -> dict[str, bytes]:
    path = ROOT / "equation_editor" / "eqbridge" / "templates" / name
    with zipfile.ZipFile(path) as zf:
        return {info.filename: zf.read(info.filename) for info in zf.infolist()
                if not info.filename.endswith("/")}


def write_package(entries: dict[str, bytes], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o644 << 16
            zf.writestr(info, entries[name], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def add_content_types(entries: dict[str, bytes], defaults: dict[str, str],
                      overrides: dict[str, str]) -> None:
    xml = entries["[Content_Types].xml"].decode("utf-8")
    for ext, ctype in defaults.items():
        if re.search(r'<Default Extension="%s"' % re.escape(ext), xml) is None:
            xml = xml.replace("</Types>", '<Default Extension="%s" ContentType="%s"/></Types>'
                              % (ext, xml_escape(ctype)))
    for part, ctype in overrides.items():
        tag = '<Override PartName="/%s" ContentType="%s"/>' % (part.lstrip("/"), xml_escape(ctype))
        existing = re.search(r'<Override PartName="/%s"[^>]*/>' % re.escape(part.lstrip("/")), xml)
        if existing is None:
            xml = xml.replace("</Types>", tag + "</Types>")
        elif existing.group(0) != tag:
            xml = xml.replace(existing.group(0), tag)
    entries["[Content_Types].xml"] = xml.encode("utf-8")


def add_relationships(entries: dict[str, bytes], rels_part: str,
                      specs: list[tuple[str, str, str]]) -> dict[str, str]:
    """Append relationships and return ``{key: rId}`` in spec order."""
    if rels_part not in entries:
        entries[rels_part] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            "</Relationships>"
        ).encode("utf-8")
    xml = entries[rels_part].decode("utf-8")
    used = {int(m) for m in re.findall(r'Id="rId(\d+)"', xml)}
    next_id = max(used, default=0) + 1
    out: dict[str, str] = {}
    additions = []
    for key_name, rtype, target in specs:
        rid = "rId%d" % next_id
        next_id += 1
        out[key_name] = rid
        additions.append('<Relationship Id="%s" Type="%s" Target="%s"/>'
                         % (rid, xml_escape(rtype), xml_escape(target)))
    xml = xml.replace("</Relationships>", "".join(additions) + "</Relationships>")
    entries[rels_part] = xml.encode("utf-8")
    return out


def store_parts(payloads: list[dict], item_index: int, host: str) -> dict[str, bytes]:
    """Return the customXml store parts for one package."""
    store_name = "customXml/item%d.xml" % item_index
    props_name = "customXml/itemProps%d.xml" % item_index
    rels_name = "customXml/_rels/item%d.xml.rels" % item_index
    raw = hashlib.sha256(("formularly-store-%s-%d" % (host, item_index)).encode()).hexdigest()[:32].upper()
    item_id = "{%s-%s-%s-%s-%s}" % (raw[0:8], raw[8:12], raw[12:16], raw[16:20], raw[20:32])
    store_xml = build_store_xml(list(payloads), config=None, generator=GENERATOR)
    props_xml = build_item_props_xml(item_id, namespace=C.FEO_NS)
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="%s" Target="itemProps%d.xml"/>'
        "</Relationships>" % (C.RT_CUSTOM_XML_PROPS, item_index)
    )
    return {
        store_name: store_xml.encode("utf-8"),
        props_name: props_xml.encode("utf-8"),
        rels_name: rels_xml.encode("utf-8"),
    }


# ---------------------------------------------------------------------------
# Word document
# ---------------------------------------------------------------------------

SHAPETYPE = (
    '<v:shapetype id="_x0000_t75" coordsize="21600,21600" o:spt="75" o:preferrelative="t" '
    'path="m@4@5l@4@11@9@11@9@5xe" filled="f" stroked="f">'
    '<v:stroke joinstyle="miter"/><v:formulas>'
    '<v:f eqn="if lineDrawn pixelLineWidth 0"/><v:f eqn="sum @0 1 0"/><v:f eqn="sum 0 0 @1"/>'
    '<v:f eqn="prod @2 1 2"/><v:f eqn="prod @3 21600 pixelWidth"/><v:f eqn="prod @3 21600 pixelHeight"/>'
    '<v:f eqn="sum @0 0 1"/><v:f eqn="prod @6 1 2"/><v:f eqn="prod @7 21600 pixelWidth"/>'
    '<v:f eqn="sum @8 21600 0"/><v:f eqn="prod @7 21600 pixelHeight"/><v:f eqn="sum @10 21600 0"/>'
    '</v:formulas><v:path o:extrusionok="f" gradientshapeok="t" o:connecttype="rect"/>'
    '<o:lock v:ext="edit" aspectratio="t"/></v:shapetype>'
)


def object_id_for(eq_id: str) -> str:
    value = int(hashlib.sha256(eq_id.encode()).hexdigest()[:8], 16) % 2_000_000_000 + 100_000_000
    return "_%d" % value


def word_object_run(eq: dict, shape_index: int, include_shapetype: bool,
                    rids: dict[str, str]) -> str:
    render = eq["render"]
    shape_id = "_x0000_i%d" % (1025 + shape_index)
    style = "width:%spt;height:%spt" % (
        ("%.2f" % float(render["width_pt"])).rstrip("0").rstrip("."),
        ("%.2f" % float(render["height_pt"])).rstrip("0").rstrip("."),
    )
    alt = "Formularly equation %s rev %d: %s" % (eq["id"], eq["rev"], eq["alt"])
    parts = [
        '<w:object w:dxaOrig="%d" w:dyaOrig="%d">' % (render["width_twips"], render["height_twips"]),
    ]
    if include_shapetype:
        parts.append(SHAPETYPE)
    parts.append(
        '<v:shape id="%s" type="#_x0000_t75" style="%s" o:ole="" alt="%s">'
        '<v:imagedata r:id="%s" o:title=""/></v:shape>'
        % (shape_id, xml_escape(style), xml_escape(alt), rids["image"])
    )
    parts.append(
        '<o:OLEObject Type="Embed" ProgID="Formularly.Equation" ShapeID="%s" '
        'DrawAspect="Content" ObjectID="%s" r:id="%s"/>'
        % (shape_id, object_id_for(eq["id"]), rids["ole"])
    )
    parts.append("</w:object>")
    return "".join(parts)


def build_docx(eqs: list[dict]) -> dict[str, bytes]:
    entries = read_template("blank.docx")
    doc_rels = "word/_rels/document.xml.rels"
    specs = []
    for eq in eqs:
        specs.append(("image:" + eq["id"], C.RT_IMAGE, eq["media_part"].split("word/", 1)[1]))
        specs.append(("ole:" + eq["id"], C.RT_OLE_OBJECT, eq["ole_part"].split("word/", 1)[1]))
    specs.append(("store", C.RT_CUSTOM_XML, "../customXml/item2.xml"))
    rids = add_relationships(entries, doc_rels, specs)
    for eq in eqs:
        entries[eq["media_part"]] = eq["emf"]
        entries[eq["ole_part"]] = eq["cfb"]
    entries.update(store_parts([eq["payload"] for eq in eqs], 2, "word"))
    add_content_types(
        entries,
        defaults={"emf": "image/x-emf"},
        overrides={
            **{eq["ole_part"]: C.CT_OLE for eq in eqs},
            "customXml/item2.xml": C.CT_XML,
            "customXml/itemProps2.xml": C.CT_CUSTOM_XML_PROPS,
        },
    )

    template = entries["word/document.xml"].decode("utf-8")
    prefix = template[: template.index("<w:body>") + len("<w:body>")]
    body: list[str] = []
    body.append('<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr>'
                '<w:r><w:t>Formularly equation samples</w:t></w:r></w:p>')
    body.append(
        '<w:p><w:r><w:t xml:space="preserve">Every equation in this document is a Formularly '
        'equation object: a vector picture drawn by Formularly with the lossless equation data '
        'stored in the embedded object and mirrored in the document store. Double-click an '
        'equation to open it in Formularly; Word keeps the picture for printing and for readers '
        'without Formularly.</w:t></w:r></w:p>'
    )
    by_name = {eq["defn"]["name"]: eq for eq in eqs}

    def display_paragraph(eq: dict, numbered: bool, bookmark_id: int) -> str:
        index = eqs.index(eq)
        run = word_object_run(eq, index, index == 0,
                              {"image": rids["image:" + eq["id"]], "ole": rids["ole:" + eq["id"]]})
        if not numbered:
            return '<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r>%s</w:r></w:p>' % run
        number = int(eq["defn"]["number"])
        bookmark = C.NUMBER_BOOKMARK_PREFIX + eq["id"][3:]
        position = int(eq["render"]["baseline_half_points"])
        equation_run = ('<w:r>%s</w:r>' % run)
        if position != 0:
            equation_run = ('<w:r><w:rPr><w:position w:val="%d"/></w:rPr>%s</w:r>' % (position, run))
        return (
            '<w:p><w:pPr><w:tabs><w:tab w:val="center" w:pos="%d"/>'
            '<w:tab w:val="right" w:pos="%d"/></w:tabs></w:pPr>'
            '<w:r><w:tab/></w:r>%s<w:r><w:tab/></w:r>'
            '<w:r><w:t>(</w:t></w:r>'
            '<w:bookmarkStart w:id="%d" w:name="%s"/>'
            '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            '<w:r><w:instrText xml:space="preserve"> SEQ Equation \\* ARABIC </w:instrText></w:r>'
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            '<w:r><w:t>%d</w:t></w:r>'
            '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
            '<w:bookmarkEnd w:id="%d"/>'
            '<w:r><w:t>)</w:t></w:r></w:p>'
            % (CONTENT_WIDTH_TWIPS // 2, CONTENT_WIDTH_TWIPS, equation_run, bookmark_id, bookmark,
               number, bookmark_id)
        )

    inline = by_name["quadratic-inline"]
    inline_run = word_object_run(inline, 0, True,
                                 {"image": rids["image:" + inline["id"]],
                                  "ole": rids["ole:" + inline["id"]]})
    position = int(inline["render"]["baseline_half_points"])
    body.append(
        '<w:p><w:r><w:t xml:space="preserve">The roots of a quadratic equation are </w:t></w:r>'
        '<w:r><w:rPr><w:position w:val="%d"/></w:rPr>%s</w:r>'
        '<w:r><w:t xml:space="preserve"> for any a \u2260 0. The picture is lowered by the '
        'baseline distance so the fraction sits on the text line.</w:t></w:r></w:p>'
        % (position, inline_run)
    )
    body.append('<w:p><w:r><w:t>Display equation (Gaussian integral)</w:t></w:r></w:p>')
    body.append(display_paragraph(by_name["gaussian-integral"], False, 0))
    body.append('<w:p><w:r><w:t>Numbered display equations</w:t></w:r></w:p>')
    body.append(display_paragraph(by_name["basel-sum"], True, 101))
    basel = by_name["basel-sum"]
    body.append(
        '<w:p><w:r><w:t xml:space="preserve">The Basel sum is equation </w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> REF %s \\h </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        '<w:r><w:t>1</w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        '<w:r><w:t xml:space="preserve">; the determinant follows as equation </w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> REF %s \\h </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        '<w:r><w:t>2</w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        '<w:r><w:t>.</w:t></w:r></w:p>'
        % (C.NUMBER_BOOKMARK_PREFIX + basel["id"][3:],
           C.NUMBER_BOOKMARK_PREFIX + by_name["matrix-determinant"]["id"][3:])
    )
    body.append(display_paragraph(by_name["matrix-determinant"], True, 102))
    body.append('<w:p><w:r><w:t>Chemistry (water synthesis)</w:t></w:r></w:p>')
    body.append(display_paragraph(by_name["water-synthesis"], False, 0))
    body.append('<w:p><w:r><w:t>Labelled arrow (ignition)</w:t></w:r></w:p>')
    body.append(display_paragraph(by_name["arrow-ignition"], False, 0))

    entries["word/document.xml"] = (
        prefix + "".join(body) + SECT_PR + "</w:body></w:document>"
    ).encode("utf-8")
    return entries


# ---------------------------------------------------------------------------
# PowerPoint presentation
# ---------------------------------------------------------------------------

NS_SLIDE = (
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:v="urn:schemas-microsoft-com:vml"'
)


def text_box(shape_id: int, name: str, x: int, y: int, cx: int, cy: int, text: str,
             *, size: int = 2400, bold: bool = False, align: str = "l") -> str:
    b = ' b="1"' if bold else ""
    return (
        '<p:sp><p:nvSpPr><p:cNvPr id="%d" name="%s"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
        '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
        '<p:txBody><a:bodyPr wrap="none" anchor="ctr" lIns="0" tIns="0" rIns="0" bIns="0"/>'
        '<a:lstStyle/><a:p><a:pPr algn="%s"/><a:r><a:rPr lang="en-US" sz="%d"%s/>'
        '<a:t>%s</a:t></a:r></a:p></p:txBody></p:sp>'
        % (shape_id, xml_escape(name), x, y, cx, cy, align, size, b, xml_escape(text))
    )


def equation_frame(eq: dict, shape_id: int, x: int, y: int, rids: dict[str, str]) -> str:
    render = eq["render"]
    cx, cy = int(render["width_emu"]), int(render["height_emu"])
    name = C.SHAPE_NAME_PREFIX + eq["id"]
    descr = "Formularly equation %s rev %d: %s" % (eq["id"], eq["rev"], eq["alt"])
    ole_obj = (
        '<p:oleObj name="%s" r:id="%s" imgW="%d" imgH="%d" progId="Formularly.Equation">'
        % (xml_escape(name), rids["ole"], cx, cy)
    )
    fallback_pic = (
        '<p:pic><p:nvPicPr><p:cNvPr id="0" name=""/><p:cNvPicPr><a:picLocks noChangeAspect="1"/>'
        '</p:cNvPicPr><p:nvPr/></p:nvPicPr>'
        '<p:blipFill><a:blip r:embed="%s"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
        '<p:spPr><a:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>'
        % (rids["image"], x, y, cx, cy)
    )
    return (
        '<p:graphicFrame><p:nvGraphicFramePr>'
        '<p:cNvPr id="%d" name="%s" descr="%s"/>'
        '<p:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></p:cNvGraphicFramePr>'
        '<p:nvPr><p:custDataLst><p:tags r:id="%s"/></p:custDataLst></p:nvPr>'
        '</p:nvGraphicFramePr>'
        '<p:xfrm><a:off x="%d" y="%d"/><a:ext cx="%d" cy="%d"/></p:xfrm>'
        '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/presentationml/2006/ole">'
        '<mc:AlternateContent><mc:Choice Requires="v">%s<p:embed/></p:oleObj></mc:Choice>'
        '<mc:Fallback>%s<p:embed/>%s</p:oleObj></mc:Fallback></mc:AlternateContent>'
        '</a:graphicData></a:graphic></p:graphicFrame>'
        % (shape_id, xml_escape(name), xml_escape(descr), rids["tags"], x, y, cx, cy,
           ole_obj, ole_obj, fallback_pic)
    )


def slide_xml(shapes: list[str]) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<p:sld %s><p:cSld><p:spTree>'
        '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
        '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
        '<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
        '%s</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>'
        % (NS_SLIDE, "".join(shapes))
    )


def build_pptx(eqs: list[dict]) -> dict[str, bytes]:
    entries = read_template("blank.pptx")
    slide_w = 9144000
    slides: list[dict] = [{"title": "Formularly equation samples",
                           "subtitle": "Own equations in PowerPoint", "eq": None}]
    for eq in eqs:
        slides.append({"title": eq["defn"]["title"], "eq": eq})

    pres = entries["ppt/presentation.xml"].decode("utf-8")
    sld_ids = ['<p:sldId id="%d" r:id="%s"/>' % (256 + i, "rId%d" % (7 + i))
               for i in range(len(slides))]
    pres = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>",
                  "<p:sldIdLst>" + "".join(sld_ids) + "</p:sldIdLst>", pres, flags=re.S)
    entries["ppt/presentation.xml"] = pres.encode("utf-8")
    slide_specs = [("slide%d" % (i + 1),
                    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide",
                    "slides/slide%d.xml" % (i + 1)) for i in range(1, len(slides))]
    add_relationships(entries, "ppt/_rels/presentation.xml.rels", slide_specs)
    add_relationships(entries, "ppt/_rels/presentation.xml.rels",
                      [("store", C.RT_CUSTOM_XML, "../customXml/item2.xml")])

    overrides: dict[str, str] = {
        "customXml/item2.xml": C.CT_XML,
        "customXml/itemProps2.xml": C.CT_CUSTOM_XML_PROPS,
        "ppt/slides/slide1.xml": "application/vnd.openxmlformats-officedocument.presentationml.slide+xml",
    }
    tags_index = 0
    for idx, slide in enumerate(slides):
        n = idx + 1
        slide_part = "ppt/slides/slide%d.xml" % n
        rels_part = "ppt/slides/_rels/slide%d.xml.rels" % n
        if n == 1:
            entries[slide_part] = slide_xml([
                text_box(2, "Title", 457200, 1600200, 8229600, 1371600,
                         slide["title"], size=4000, bold=True),
                text_box(3, "Subtitle", 457200, 3200400, 8229600, 914400,
                         slide["subtitle"], size=2000),
            ]).encode("utf-8")
            continue
        eq = slide["eq"]
        if rels_part not in entries:
            entries[rels_part] = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" '
                'Target="../slideLayouts/slideLayout7.xml"/>'
                "</Relationships>"
            ).encode("utf-8")
        specs = [("image", C.RT_IMAGE, "../media/eqe_%s.emf" % eq["id"]),
                 ("ole", C.RT_OLE_OBJECT, "../embeddings/eqe_%s.bin" % eq["id"])]
        tags_index += 1
        tags_part = "ppt/tags/tag%d.xml" % tags_index
        specs.append(("tags", C.RT_TAGS, "../tags/tag%d.xml" % tags_index))
        rids = add_relationships(entries, rels_part, specs)
        cx, cy = int(eq["render"]["width_emu"]), int(eq["render"]["height_emu"])
        x = max(0, (slide_w - cx) // 2)
        y = 2600000
        shapes = [text_box(2, "Title", 457200, 274320, 8229600, 685800, slide["title"],
                           size=2800, bold=True),
                  equation_frame(eq, 3, x, y, rids)]
        if eq["defn"].get("number"):
            number = int(eq["defn"]["number"])
            shapes.append(text_box(
                4, "feqnum_%s" % eq["id"][3:], slide_w - 914400, y, 457200, cy,
                "(%d)" % number, size=1800,
            ))
        entries[slide_part] = slide_xml(shapes).encode("utf-8")
        entries["ppt/media/eqe_%s.emf" % eq["id"]] = eq["emf"]
        entries["ppt/embeddings/eqe_%s.bin" % eq["id"]] = eq["cfb"]
        payload = eq["payload"]
        tags_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<p:tagLst xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            '<p:tag name="FEQ_ID" val="%s"/><p:tag name="FEQ_REV" val="%d"/>'
            '<p:tag name="FEQ_HASH" val="%s"/><p:tag name="FEQ_KIND" val="%s"/>'
            '</p:tagLst>'
            % (xml_escape(payload["id"]), int(payload["rev"]),
               xml_escape(payload["hashes"]["payload"]), xml_escape(payload["kind"]))
        )
        entries[tags_part] = tags_xml.encode("utf-8")
        overrides["/" + tags_part] = C.CT_TAGS
        overrides["/" + slide_part] = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
        overrides["/" + "ppt/embeddings/eqe_%s.bin" % eq["id"]] = C.CT_OLE

    entries.update(store_parts([eq["payload"] for eq in eqs], 2, "powerpoint"))
    add_content_types(entries, defaults={"emf": "image/x-emf"}, overrides=overrides)
    app = entries.get("docProps/app.xml", b"").decode("utf-8")
    app = re.sub(r"<Slides>\d+</Slides>", "<Slides>%d</Slides>" % len(slides), app)
    entries["docProps/app.xml"] = app.encode("utf-8")
    return entries


# ---------------------------------------------------------------------------
# .eqe files and link examples
# ---------------------------------------------------------------------------

def build_eqe_files(parsed: dict) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for defn in EQE_EQUATIONS:
        info = parsed[defn["name"]]
        out[defn["name"] + ".eqe"] = {
            "format": "equation-editor",
            "version": 1,
            "title": defn["title"],
            "description": defn["description"],
            "latex": info["latex"],
            "ast": info["ast"],
        }
    return out


def link_cases() -> list[dict]:
    """formularly:// address cases with their expected outcome."""
    return [
        {
            "name": "edit-panel-word",
            "url": "formularly://edit?file={FILE_QUADRATIC}&mode=panel&origin=word&title=Quadratic%20formula",
            "valid": True,
            "action": "edit", "mode": "panel", "origin": "word", "title": "Quadratic formula",
            "expected": "Formularly opens the file with the equation loaded in the panel beside the document.",
        },
        {
            "name": "open-window",
            "url": "formularly://open?path={FILE_GAUSSIAN}&mode=window",
            "valid": True,
            "action": "open", "mode": "window", "origin": "", "title": "",
            "expected": "Formularly opens the file in a separate window.",
        },
        {
            "name": "edit-request-id",
            "url": "formularly://edit?file={FILE_MATRIX}&mode=panel&origin=powerpoint&id=0123456789abcdef0123456789abcdef",
            "valid": True,
            "action": "edit", "mode": "panel", "origin": "powerpoint", "title": "",
            "expected": "The request carries the 32-hex request id; a reused id is refused with 409.",
        },
        {
            "name": "edit-file-address",
            "url": "formularly://edit?file={FILE_URL_GAUSSIAN}&mode=panel",
            "valid": True,
            "action": "edit", "mode": "panel", "origin": "", "title": "",
            "expected": "A local file:// address is accepted the same way as a plain path.",
        },
        {
            "name": "edit-plus-and-space",
            "url": "formularly://edit?file={FILE_SPACED}&mode=window&title=Space%20and%20%2B%20plus",
            "valid": True,
            "action": "edit", "mode": "window", "origin": "", "title": "Space and + plus",
            "expected": "Percent-encoded spaces and plus signs decode literally.",
        },
        {
            "name": "missing-file",
            "url": "formularly://edit?file={MISSING_FILE}&mode=panel",
            "valid": False, "error": "file_not_found",
            "expected": "A clear document-not-found error; Formularly stays usable.",
        },
        {
            "name": "relative-path",
            "url": "formularly://edit?file=quadratic-formula.eqe",
            "valid": False, "error": "relative_path",
            "expected": "Relative paths are refused with a clear message.",
        },
        {
            "name": "unsupported-extension",
            "url": "formularly://edit?file={FILE_UNSUPPORTED}&mode=panel",
            "valid": False, "error": "unsupported_file_type",
            "expected": "An .exe path is refused as an unsupported document type.",
        },
        {
            "name": "unknown-action",
            "url": "formularly://bogus?file={FILE_QUADRATIC}",
            "valid": False, "error": "invalid_action",
            "expected": "An unknown action is refused with a clear message.",
        },
        {
            "name": "unknown-parameter",
            "url": "formularly://edit?file={FILE_QUADRATIC}&colour=red",
            "valid": False, "error": "unknown_parameter",
            "expected": "Unknown query parameters are refused.",
        },
        {
            "name": "fragment",
            "url": "formularly://edit?file={FILE_QUADRATIC}#fragment",
            "valid": False, "error": "invalid_url",
            "expected": "A fragment in a formularly:// address is refused.",
        },
        {
            "name": "missing-file-parameter",
            "url": "formularly://edit?mode=panel",
            "valid": False, "error": "missing_parameter",
            "expected": "An address without file or path is refused.",
        },
        {
            "name": "bad-mode",
            "url": "formularly://edit?file={FILE_QUADRATIC}&mode=sideways",
            "valid": False, "error": "invalid_mode",
            "expected": "Only mode=panel and mode=window are accepted.",
        },
        {
            "name": "bad-request-id",
            "url": "formularly://edit?file={FILE_QUADRATIC}&id=not-hex",
            "valid": False, "error": "invalid_request_id",
            "expected": "The request id must be 32 hexadecimal characters.",
        },
        {
            "name": "both-file-and-path",
            "url": "formularly://edit?file={FILE_QUADRATIC}&path={FILE_GAUSSIAN}",
            "valid": False, "error": "duplicate_parameter",
            "expected": "Passing both file and path is refused.",
        },
        {
            "name": "wrong-scheme",
            "url": "https://example.invalid/edit?file={FILE_QUADRATIC}",
            "valid": False, "error": "unsupported_scheme",
            "expected": "Only formularly:// addresses are accepted.",
        },
        {
            "name": "new-editor",
            "url": "formularly://new",
            "valid": None,
            "expected": "Documented shortcut that opens an empty editor; handled by the launcher, not by the edit/open parser.",
        },
    ]


def _quote_path(path: Path) -> str:
    from urllib.parse import quote
    return quote(str(path), safe="")


def _file_url(path: Path) -> str:
    from urllib.parse import quote
    posix = path.as_posix()
    if not posix.startswith("/"):
        posix = "/" + posix
    return "file://" + quote(posix, safe="/")


CASE_FILES = {
    "quadratic": "quadratic-formula.eqe",
    "gaussian": "gaussian-integral.eqe",
    "matrix": "matrix-determinant.eqe",
    "spaced": "spaced name + plus.eqe",
    "missing": "missing-file.eqe",
    "unsupported": "links.md",
}


def expand_link(url: str, fixtures: Path) -> str:
    mapping = {
        "{FILE_QUADRATIC}": _quote_path(fixtures / CASE_FILES["quadratic"]),
        "{FILE_GAUSSIAN}": _quote_path(fixtures / CASE_FILES["gaussian"]),
        "{FILE_MATRIX}": _quote_path(fixtures / CASE_FILES["matrix"]),
        "{FILE_SPACED}": _quote_path(fixtures / CASE_FILES["spaced"]),
        "{FILE_URL_GAUSSIAN}": _file_url(fixtures / CASE_FILES["gaussian"]),
        "{MISSING_FILE}": _quote_path(fixtures / CASE_FILES["missing"]),
        "{FILE_UNSUPPORTED}": _quote_path(fixtures / CASE_FILES["unsupported"]),
    }
    for key, value in mapping.items():
        url = url.replace(key, value)
    return url


def write_links(out: Path) -> None:
    cases = link_cases()
    doc = {
        "format": "formularly-links",
        "version": 1,
        "description": "formularly:// link examples for the Word/PowerPoint host checks",
        "placeholders": CASE_FILES,
        "cases": cases,
    }
    (out / "links.json").write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    lines = [
        "# formularly:// link examples",
        "",
        "These are the link cases used by the host checks in the Word and PowerPoint",
        "test plan. Each address is a template: replace the `{...}` placeholders with",
        "the percent-encoded absolute path of the matching file in this folder",
        "(the table in `links.json` names the file for each placeholder).",
        "",
        "To print ready-to-use links for the current checkout, run:",
        "",
        "```bash",
        "node tests/fixtures/word-powerpoint/make-links.mjs",
        "node tests/fixtures/word-powerpoint/make-links.mjs --json",
        "```",
        "",
        "| Case | Address | Expected |",
        "| --- | --- | --- |",
    ]
    for item in cases:
        expected = item["expected"].replace("|", "\\|")
        lines.append("| %s | `%s` | %s |" % (item["name"], item["url"], expected))
    lines.append("")
    (out / "links.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    # A copy of the quadratic file whose name carries a space and a plus sign,
    # used by the percent-encoding link case.
    (out / "spaced name + plus.eqe").write_bytes((out / "quadratic-formula.eqe").read_bytes())


# ---------------------------------------------------------------------------
# Verification against the repository handoff parser
# ---------------------------------------------------------------------------

def verify_links_against_parser(out: Path) -> dict:
    from equation_editor import handoff
    doc = json.loads((out / "links.json").read_text(encoding="utf-8"))
    checked = 0
    for case in doc["cases"]:
        if case["valid"] is None:
            continue
        checked += 1
        url = expand_link(case["url"], out)
        try:
            parsed = handoff.parse_handoff_url(url)
        except handoff.HandoffError as exc:
            if case["valid"]:
                raise SystemExit("link %s should be valid but failed: %s" % (case["name"], exc.message))
            if exc.code != case["error"]:
                raise SystemExit("link %s expected error %s, got %s (%s)"
                                 % (case["name"], case["error"], exc.code, exc.message))
            continue
        if not case["valid"]:
            raise SystemExit("link %s should be refused but parsed as %r" % (case["name"], parsed))
        if parsed["action"] != case["action"] or parsed["mode"] != case["mode"]:
            raise SystemExit("link %s parsed differently: %r" % (case["name"], parsed))
        if case["title"] and parsed["title"] != case["title"]:
            raise SystemExit("link %s title differs: %r" % (case["name"], parsed["title"]))
    return {"checked": checked}


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    out = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE
    out.mkdir(parents=True, exist_ok=True)
    parse_args = []
    seen = set()
    for defs in (DOCX_EQUATIONS, PPTX_EQUATIONS):
        for d in defs:
            key = (d["name"], d["kind"], d["latex"])
            if key not in seen:
                seen.add(key)
                parse_args.append({"name": d["name"], "kind": d["kind"], "latex": d["latex"]})
    for d in EQE_EQUATIONS:
        key = (d["name"], "display", d["latex"])
        if key not in seen:
            seen.add(key)
            parse_args.append({"name": d["name"], "kind": "display", "latex": d["latex"]})
    parsed = parse_latex(parse_args)

    docx_eqs = [build_equation(d, parsed, "word") for d in DOCX_EQUATIONS]
    pptx_eqs = [build_equation(d, parsed, "powerpoint") for d in PPTX_EQUATIONS]

    docx = build_docx(docx_eqs)
    write_package(docx, out / "own-equations.docx")
    pptx = build_pptx(pptx_eqs)
    write_package(pptx, out / "own-equations.pptx")

    for name, doc in build_eqe_files(parsed).items():
        (out / name).write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    write_links(out)
    link_report = verify_links_against_parser(out)

    summary = {
        "docx": {"file": "own-equations.docx", "equations": len(docx_eqs),
                 "parts": len(docx), "sha256": sha256_hex((out / "own-equations.docx").read_bytes())},
        "pptx": {"file": "own-equations.pptx", "equations": len(pptx_eqs),
                 "parts": len(pptx), "sha256": sha256_hex((out / "own-equations.pptx").read_bytes())},
        "eqe": [d["name"] + ".eqe" for d in EQE_EQUATIONS],
        "links": link_report,
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
