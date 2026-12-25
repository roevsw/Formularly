"""Draw a contact sheet of the generated icons for a quick visual review.

    python3 scripts/make_icon_sheet.py [--out docs/icon-sheet.png]

The sheet shows the application mark and the document icon at every size they
are shipped in, on a light and on a dark surface, so edge quality and the
small-size weight compensation can be judged at a glance.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from iconkit import builder  # noqa: E402

MARK_SIZES = (256, 128, 64, 48, 32, 24, 16)
DOCUMENT_SIZES = (128, 64, 48, 32, 24, 16)

LIGHT = (244, 246, 251)
DARK = (24, 28, 38)
INK_LIGHT = (30, 41, 59)
INK_DARK = (203, 213, 225)


def _tile(canvas: Image.Image, icon: Image.Image, x: int, y: int, label: str, ink) -> None:
    canvas.alpha_composite(icon, (x, y + 18))
    ImageDraw.Draw(canvas).text((x, y), label, fill=ink)


def build_sheet(generated: Path, out: Path) -> None:
    mark = [Image.open(generated / f"desktop/build/icons/{size}x{size}.png").convert("RGBA") for size in MARK_SIZES]
    eqe = [Image.open(generated / f"packaging/linux/hicolor/{size}x{size}/mimetypes/application-x-formularly-eqe.png").convert("RGBA")
           for size in DOCUMENT_SIZES]

    width, height = 1040, 830
    canvas = Image.new("RGBA", (width, height), LIGHT + (255,))
    draw = ImageDraw.Draw(canvas)
    try:
        title_font = ImageFont.load_default(size=16)
        label_font = ImageFont.load_default(size=11)
    except TypeError:  # older Pillow without sized default font
        title_font = label_font = ImageFont.load_default()

    draw.text((24, 14), "Formularly icons — rendered from assets/source/*.svg", fill=INK_LIGHT, font=title_font)

    x = 24
    for image in mark:
        _tile(canvas, image, x, 56, f"{image.width}", INK_LIGHT)
        x += image.width + 18

    x = 24
    for image in eqe:
        _tile(canvas, image, x, 352, f"{image.width}", INK_LIGHT)
        x += image.width + 18

    draw.rectangle((0, 500, width, height), fill=DARK)
    x = 24
    for image in mark:
        _tile(canvas, image, x, 518, f"{image.width}", INK_DARK)
        x += image.width + 18

    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out, optimize=True)
    print(f"wrote {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generated", default=str(ROOT / "assets" / "generated"))
    parser.add_argument("--out", default=str(ROOT / "docs" / "icon-sheet.png"))
    args = parser.parse_args(argv)
    build_sheet(Path(args.generated), Path(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
