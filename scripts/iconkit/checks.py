"""Validation for the generated icon set and for the files that reference it.

Every check returns a ``(name, ok, detail)`` tuple so both the command line
tool and the unit tests can use the same code and print the same numbers.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from . import containers
from .builder import MANIFEST_NAME, find_manifest, render_all, sha256
from .targets import ASSETS, SOURCES, icns_plan


@dataclass
class Result:
    name: str
    ok: bool
    detail: str = ""


def _decode(data: bytes) -> np.ndarray:
    """Decode PNG/ICO/ICNS bytes through Pillow into an RGBA array."""
    from io import BytesIO

    with Image.open(BytesIO(data)) as image:
        image.load()
        return np.asarray(image.convert("RGBA"))


def _relative_luminance(rgb: np.ndarray) -> np.ndarray:
    channels = rgb.astype(np.float64) / 255.0
    linear = np.where(channels <= 0.04045, channels / 12.92, ((channels + 0.055) / 1.055) ** 2.4)
    return 0.2126 * linear[..., 0] + 0.7152 * linear[..., 1] + 0.0722 * linear[..., 2]


def contrast_ratio(foreground: tuple[int, int, int], background: tuple[int, int, int]) -> float:
    """WCAG contrast ratio between two sRGB colours."""
    def luminance(colour):
        channels = np.array(colour, dtype=np.float64) / 255.0
        linear = np.where(channels <= 0.04045, channels / 12.92, ((channels + 0.055) / 1.055) ** 2.4)
        return float(0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2])

    a, b = luminance(foreground), luminance(background)
    lighter, darker = max(a, b), min(a, b)
    return (lighter + 0.05) / (darker + 0.05)


# ---------------------------------------------------------------------------
# Container structure


def check_png(path: str, data: bytes) -> Result:
    try:
        header = containers.read_png_header(data)
    except ValueError as exc:
        return Result(f"png structure {path}", False, str(exc))
    # Names such as icon-192.png, 16x16/... or formularly-eqe-256.png carry their pixel size.
    match = re.search(r"-(\d+)$", Path(path).stem) or re.search(r"(\d+)x\1", path)
    expected = int(match.group(1)) if match else None
    if header.bit_depth != 8 or header.color_type != 6 or header.interlace != 0:
        return Result(f"png structure {path}", False,
                      f"bit depth {header.bit_depth}, colour type {header.color_type}, interlace {header.interlace}")
    if header.width != header.height:
        return Result(f"png structure {path}", False, f"{header.width}x{header.height} is not square")
    if expected is not None and expected != header.width:
        return Result(f"png structure {path}", False, f"name says {expected}, image is {header.width}")
    pixels = _decode(data)
    if pixels.shape[0] != header.width:
        return Result(f"png structure {path}", False, "Pillow decoded a different size")
    return Result(f"png structure {path}", True, f"{header.width}x{header.height}, 8-bit RGBA")


def check_ico(path: str, data: bytes, expected_sizes: tuple[int, ...]) -> Result:
    try:
        entries = containers.parse_ico(data)
    except ValueError as exc:
        return Result(f"ico structure {path}", False, str(exc))
    sizes = tuple(sorted(entry.width for entry in entries))
    if sizes != tuple(sorted(expected_sizes)):
        return Result(f"ico structure {path}", False, f"sizes {sizes} != {sorted(expected_sizes)}")
    png_entries = [entry.width for entry in entries if entry.encoding == "png"]
    dib_entries = [entry.width for entry in entries if entry.encoding == "bmp"]
    if 256 in expected_sizes and 256 not in png_entries:
        return Result(f"ico structure {path}", False, "the 256 px entry is not PNG compressed")
    if any(size >= 256 for size in dib_entries):
        return Result(f"ico structure {path}", False, "a 256 px DIB entry was written")
    if any(entry.bit_count != 32 for entry in entries):
        return Result(f"ico structure {path}", False, "an entry is not 32-bit")
    opened = sorted(width for width, _height in Image.open(__import__("io").BytesIO(data)).info.get("sizes", set()))
    if opened and opened != list(sizes):
        return Result(f"ico structure {path}", False, f"Pillow reports {opened}")
    return Result(f"ico structure {path}", True,
                  f"{len(entries)} images {list(sizes)}; PNG {png_entries}; DIB {dib_entries}")


def check_icns(path: str, data: bytes) -> Result:
    try:
        chunks = containers.parse_icns(data)
    except ValueError as exc:
        return Result(f"icns structure {path}", False, str(exc))
    planned = [kind for kind, _ in icns_plan(path)]
    kinds = [kind for kind, _, _ in chunks]
    if kinds != planned:
        return Result(f"icns structure {path}", False, f"chunk types {kinds} != {planned}")
    for kind, _length, payload in chunks:
        expected = containers.ICNS_TYPES[kind]
        width, height = containers.decode_png_size(payload)
        if (width, height) != (expected, expected):
            return Result(f"icns structure {path}", False, f"{kind} holds {width}x{height}")
        _decode(payload)
    opened = Image.open(__import__("io").BytesIO(data))
    opened.load()
    return Result(f"icns structure {path}", True,
                  f"{len(chunks)} chunks, largest {max(containers.ICNS_TYPES[k] for k in kinds)} px")


def check_svg(path: str, data: bytes) -> Result:
    try:
        root = ET.fromstring(data.decode("utf-8"))
    except ET.ParseError as exc:
        return Result(f"svg structure {path}", False, str(exc))
    viewbox = root.get("viewBox")
    if viewbox != "0 0 512 512":
        return Result(f"svg structure {path}", False, f"viewBox {viewbox!r}")
    text = data.decode("utf-8")
    if "base64" in text or "<image" in text:
        return Result(f"svg structure {path}", False, "raster data embedded in the vector source")
    if "<path" not in text:
        return Result(f"svg structure {path}", False, "no outlines")
    return Result(f"svg structure {path}", True, f"viewBox {viewbox}, {len(data)} bytes of outlines")


# ---------------------------------------------------------------------------
# Appearance


def check_mark_appearance(path: str, data: bytes) -> Result:
    pixels = _decode(data)
    size = pixels.shape[0]
    alpha = pixels[..., 3]
    if alpha[0, 0] != 0 or alpha[0, -1] != 0 or alpha[-1, 0] != 0 or alpha[-1, -1] != 0:
        return Result(f"mark appearance {path}", False, "corners are not transparent")
    centre = pixels[size // 2, size // 2]
    if centre[3] < 250:
        return Result(f"mark appearance {path}", False, "centre pixel is not opaque")
    opaque = pixels[alpha > 200][:, :3].astype(np.int64)
    if len(opaque) == 0:
        return Result(f"mark appearance {path}", False, "no opaque pixels")
    blue_dominant = float((opaque[:, 2] > opaque[:, 0] + 40).mean())
    if blue_dominant < 0.75:
        return Result(f"mark appearance {path}", False, f"only {blue_dominant:.0%} of pixels are blue")
    white = ((pixels[..., 0] > 190) & (pixels[..., 1] > 190) & (pixels[..., 2] > 190) & (alpha > 150)).sum()
    coverage = white / float(size * size)
    if not (0.004 <= coverage <= 0.12):
        return Result(f"mark appearance {path}", False, f"glyph coverage {coverage:.1%} out of range")
    return Result(f"mark appearance {path}", True,
                  f"{size}px: corners clear, {blue_dominant:.0%} blue, glyph {coverage:.1%}")


def check_document_appearance(path: str, data: bytes) -> Result:
    pixels = _decode(data)
    size = pixels.shape[0]
    alpha = pixels[..., 3]
    if alpha[0, 0] != 0:
        return Result(f"document appearance {path}", False, "corner is not transparent")
    opaque = pixels[alpha > 200]
    white = ((opaque[:, 0] > 235) & (opaque[:, 1] > 235) & (opaque[:, 2] > 235)).mean()
    blue = ((opaque[:, 2].astype(int) > opaque[:, 0].astype(int) + 40)).mean()
    if size >= 32 and white < 0.25:
        return Result(f"document appearance {path}", False, f"page is only {white:.0%} white")
    if blue < 0.15:
        return Result(f"document appearance {path}", False, f"only {blue:.0%} of pixels are blue")
    return Result(f"document appearance {path}", True,
                  f"{size}px: page {white:.0%} white, {blue:.0%} blue")


# ---------------------------------------------------------------------------
# Tree level


def _container_sizes(path: str, data: bytes) -> list[int]:
    """Pixel sizes held in a generated container, in ascending order."""
    try:
        if path.endswith(".png"):
            return [containers.read_png_header(data).width]
        if path.endswith(".ico"):
            return sorted(entry.width for entry in containers.parse_ico(data))
        if path.endswith(".icns"):
            return sorted(containers.ICNS_TYPES[kind] for kind, _, _ in containers.parse_icns(data))
    except ValueError:
        return []
    return []


def check_manifest(out_dir: Path) -> list[Result]:
    results: list[Result] = []
    manifest_path = find_manifest(out_dir)
    if not manifest_path.exists():
        return [Result("manifest", False, f"{MANIFEST_NAME} is missing")]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    listed = {item["path"]: item for item in manifest["files"]}
    on_disk = {p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*") if p.is_file()}
    on_disk.discard(manifest_path.relative_to(out_dir).as_posix())
    missing = sorted(set(listed) - on_disk)
    # When the tree has been synced into a project root the directory holds
    # the whole project, so only the listed files are this generator's business.
    project_mode = (out_dir / "app" / "manifest.webmanifest").exists() and (out_dir / "equation_editor").is_dir()
    extra = [] if project_mode else sorted(on_disk - set(listed))
    detail = f"{len(listed)} files listed, {len(missing)} missing"
    if not project_mode:
        detail += f", {len(extra)} extra"
    if missing or extra:
        detail += f" ({', '.join((missing + extra)[:4])})"
    header_ok = (manifest.get("file_count") == len(listed)
                 and manifest.get("sources") == sorted(SOURCES.values())
                 and manifest.get("generator") == "scripts/build_icons.py")
    if not header_ok:
        detail += f"; header says file_count={manifest.get('file_count')}, generator={manifest.get('generator')!r}"
    results.append(Result("manifest file list", not missing and not extra and header_ok, detail))
    changed = [path for path, item in listed.items()
               if path in on_disk and (
                   sha256((out_dir / path).read_bytes()) != item["sha256"]
                   or (out_dir / path).stat().st_size != item["bytes"])]
    results.append(Result("manifest checksums", not changed,
                          "all digests and sizes match" if not changed else f"changed: {', '.join(changed[:4])}"))
    total = sum(item["bytes"] for item in manifest["files"])
    wrong_sizes = [path for path, item in listed.items()
                   if path in on_disk
                   and sorted(item.get("sizes", [])) != _container_sizes(path, (out_dir / path).read_bytes())]
    size_detail = f"{len(listed)} files, {total} bytes"
    if wrong_sizes:
        size_detail += f"; sizes differ for {', '.join(wrong_sizes[:4])}"
    results.append(Result("generated size", total == manifest["total_bytes"] and not wrong_sizes, size_detail))
    return results


def check_generated(out_dir: Path) -> list[Result]:
    """Validate every generated file: containers, appearance, manifest."""
    results: list[Result] = []
    results.extend(check_manifest(out_dir))
    for asset in ASSETS:
        if asset.kind == "png":
            for size in asset.sizes:
                path = asset.path.format(size=size)
                target = out_dir / path
                if not target.exists():
                    results.append(Result(f"png structure {path}", False, "missing"))
                    continue
                data = target.read_bytes()
                results.append(check_png(path, data))
                checker = check_mark_appearance if asset.source == "mark" else check_document_appearance
                results.append(checker(path, data))
        elif asset.kind == "ico":
            target = out_dir / asset.path
            if not target.exists():
                results.append(Result(f"ico structure {asset.path}", False, "missing"))
                continue
            results.append(check_ico(asset.path, target.read_bytes(), asset.sizes))
        elif asset.kind == "icns":
            target = out_dir / asset.path
            if not target.exists():
                results.append(Result(f"icns structure {asset.path}", False, "missing"))
                continue
            results.append(check_icns(asset.path, target.read_bytes()))
        elif asset.kind == "svg":
            target = out_dir / asset.path
            if not target.exists():
                results.append(Result(f"svg structure {asset.path}", False, "missing"))
                continue
            results.append(check_svg(asset.path, target.read_bytes()))
    return results


def check_fresh(out_dir: Path, source_dir: Path) -> list[Result]:
    """Regenerate in memory and compare with the committed tree."""
    outputs = render_all(source_dir)
    results: list[Result] = []
    stale = []
    for path, data in sorted(outputs.items()):
        target = out_dir / path
        if not target.exists() or target.read_bytes() != data:
            stale.append(path)
    results.append(Result("generated tree is current", not stale,
                          "every file matches the vector sources" if not stale
                          else f"{len(stale)} stale files, e.g. {', '.join(stale[:4])}"))
    return results


# ---------------------------------------------------------------------------
# Contrast and design fidelity


def check_contrast() -> list[Result]:
    stops = {"#2f63e8": (0x2F, 0x63, 0xE8), "#1741a8": (0x17, 0x41, 0xA8), "#0d2c7a": (0x0D, 0x2C, 0x7A)}
    results = []
    for name, rgb in stops.items():
        ratio = contrast_ratio((255, 255, 255), rgb)
        results.append(Result(f"white glyph on {name}", ratio >= 4.5, f"contrast {ratio:.2f}:1"))
    ratio = contrast_ratio((0x1B, 0x47, 0xB3), (255, 255, 255))
    results.append(Result("document glyph on white page", ratio >= 4.5, f"contrast {ratio:.2f}:1"))
    return results


def check_fidelity(out_dir: Path, repo: Path) -> list[Result]:
    """Compare the renders with the icons the project already ships."""
    references = [
        (out_dir / "app/assets/icons/icon-512.png", repo / "app/assets/icons/icon-512.png", 6.0),
        (out_dir / "app/assets/icons/icon-192.png", repo / "app/assets/icons/icon-192.png", 8.0),
        (out_dir / "office/word-addin/assets/icon-80.png", repo / "office/word-addin/assets/icon-80.png", 10.0),
        (out_dir / "office/word-addin/assets/icon-32.png", repo / "office/word-addin/assets/icon-32.png", 12.0),
    ]
    results = []
    for generated, existing, limit in references:
        if not existing.exists() or not generated.exists():
            results.append(Result(f"matches shipped {existing.name}", False, "file missing"))
            continue
        mine = _decode(generated.read_bytes()).astype(np.int16)
        theirs = _decode(existing.read_bytes()).astype(np.int16)
        if mine.shape != theirs.shape:
            results.append(Result(f"matches shipped {existing.name}", False,
                                  f"shape {mine.shape} vs {theirs.shape}"))
            continue
        difference = float(np.abs(mine - theirs).mean())
        results.append(Result(f"matches shipped {existing.name}", difference <= limit,
                              f"mean channel difference {difference:.2f}/255 (limit {limit})"))
    return results


# ---------------------------------------------------------------------------
# Project wiring


OFFICE_IMAGE = re.compile(r'https://localhost:8443/([^"\s]+\.png)')


def check_project(repo: Path, out_dir: Path) -> list[Result]:
    """Check the manifests and pages that reference icons inside the project."""
    results: list[Result] = []

    manifest = repo / "app/manifest.webmanifest"
    if manifest.exists():
        data = json.loads(manifest.read_text(encoding="utf-8"))
        bad = []
        for icon in data.get("icons", []):
            target = repo / "app" / icon["src"]
            if not target.exists():
                bad.append(f"{icon['src']} missing")
                continue
            width, height = containers.decode_png_size(target.read_bytes())
            if f"{width}x{height}" != icon.get("sizes"):
                bad.append(f"{icon['src']} is {width}x{height}, manifest says {icon.get('sizes')}")
        results.append(Result("web manifest icons", not bad,
                              f"{len(data.get('icons', []))} entries resolve" if not bad else "; ".join(bad)))
        generated = {icon["src"] for icon in data.get("icons", [])}
        results.append(Result("web manifest icons are produced by the generator",
                              all((out_dir / "app" / src).exists() for src in generated),
                              f"{len(generated)} icon paths covered"))

    index = repo / "app/index.html"
    if index.exists():
        text = index.read_text(encoding="utf-8")
        links = re.findall(r'<link[^>]+rel="(?:icon|apple-touch-icon)"[^>]*>', text)
        missing = []
        for tag in links:
            href = re.search(r'href="([^"]+)"', tag)
            if href and not (repo / "app" / href.group(1)).exists():
                missing.append(href.group(1))
        results.append(Result("index.html icon links", bool(links) and not missing,
                              f"{len(links)} links, all present" if links and not missing
                              else f"missing: {', '.join(missing) or 'no icon link found'}"))

    for host in ("word", "powerpoint"):
        manifest_path = repo / "office" / f"{host}-addin" / "manifest.xml"
        if not manifest_path.exists():
            results.append(Result(f"{host} manifest icons", False, "manifest.xml missing"))
            continue
        text = manifest_path.read_text(encoding="utf-8")
        references = sorted(set(OFFICE_IMAGE.findall(text)))
        problems = []
        for ref in references:
            target = repo / ref
            if not target.exists():
                problems.append(f"{ref} missing")
                continue
            width, height = containers.decode_png_size(target.read_bytes())
            sizes_in_name = re.findall(r"(\d+)", Path(ref).stem)
            if sizes_in_name and int(sizes_in_name[-1]) != width:
                problems.append(f"{ref} is {width}px")
        results.append(Result(f"{host} manifest icons", bool(references) and not problems,
                              f"{len(references)} images resolve at the right size" if references and not problems
                              else "; ".join(problems) or "no icon URLs found"))

    desktop = repo / "desktop/package.json"
    if desktop.exists():
        data = json.loads(desktop.read_text(encoding="utf-8"))
        build = data.get("build", {})
        if build:
            linux_icon = build.get("linux", {}).get("icon")
            ok = bool(linux_icon) and (repo / "desktop" / linux_icon).resolve().exists()
            results.append(Result("desktop linux icon path", ok,
                                  f"{linux_icon} resolves" if ok else f"{linux_icon} does not resolve"))
        else:
            entry = data.get("main") or "main.js"
            entry_path = repo / "desktop" / entry
            results.append(Result("desktop launcher entry", entry_path.is_file(),
                                  f"{entry} exists" if entry_path.is_file() else f"{entry} is missing"))
        results.append(Result("desktop build icons are generated",
                              (out_dir / "desktop/build/icon.ico").exists()
                              and (out_dir / "desktop/build/icon.icns").exists()
                              and (out_dir / "desktop/build/icon.png").exists(),
                              "desktop/build/icon.ico, icon.icns and icon.png are in the generated tree"))

    manifest_path = find_manifest(out_dir)
    if manifest_path.exists():
        listed = json.loads(manifest_path.read_text(encoding="utf-8"))["files"]
        changed = []
        for item in listed:
            target = repo / item["path"]
            source = out_dir / item["path"]
            if not target.exists():
                changed.append(f"{item['path']} missing")
            elif not source.exists() or sha256(target.read_bytes()) != sha256(source.read_bytes()):
                changed.append(item["path"])
        results.append(Result("project copies match the generated tree", not changed,
                              f"{len(listed)} files match" if not changed
                              else f"changed: {', '.join(changed[:4])}"))
        listed_paths = {item["path"] for item in listed}
        unaccounted = []
        for top in ("app", "desktop", "office", "packaging", "scripts"):
            base = repo / top
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*")):
                if not path.is_file() or path.suffix.lower() not in (".png", ".ico", ".icns"):
                    continue
                rel = path.relative_to(repo).as_posix()
                if rel not in listed_paths:
                    unaccounted.append(rel)
        results.append(Result("no unaccounted icon files", not unaccounted,
                              "every icon file comes from the generator" if not unaccounted
                              else f"{len(unaccounted)} not generated: {', '.join(unaccounted[:4])}"))
        unresolved = []
        linux_install = repo / "packaging" / "linux" / "install.sh"
        if linux_install.exists():
            text = linux_install.read_text(encoding="utf-8")
            for size in (16, 24, 32, 48, 64, 128, 256, 512):
                for kind, name in (("apps", "formularly.png"), ("mimetypes", "application-x-formularly-eqe.png")):
                    rel = f"packaging/linux/hicolor/{size}x{size}/{kind}/{name}"
                    if (f"$SCRIPT_DIR/hicolor/${{size}}x${{size}}/{kind}/{name}" not in text
                            or rel not in listed_paths):
                        unresolved.append(rel)
        linux_appimage = repo / "packaging" / "linux" / "build_appimage.sh"
        if linux_appimage.exists():
            text = linux_appimage.read_text(encoding="utf-8")
            rel = "packaging/linux/hicolor/512x512/apps/formularly.png"
            if "$SCRIPT_DIR/hicolor/512x512/apps/formularly.png" not in text or rel not in listed_paths:
                unresolved.append(rel)
        win_scripts = [repo / "scripts" / "windows" / name for name in ("install.ps1", "common.ps1")]
        win_scripts = [path for path in win_scripts if path.exists()]
        if win_scripts:
            text = "\n".join(path.read_text(encoding="utf-8") for path in win_scripts).replace("\\", "/")
            rel = "scripts/windows/payload/formularly.ico"
            if "payload/formularly.ico" not in text or rel not in listed_paths:
                unresolved.append(rel)
        results.append(Result("installer scripts use generated icons", not unresolved,
                              "Linux install, AppImage and Windows payload resolve" if not unresolved
                              else f"not generated: {', '.join(unresolved[:4])}"))
    return results
