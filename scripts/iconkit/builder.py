"""Turn the vector sources into every file listed in :mod:`iconkit.targets`."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import containers, svg as svgmod
from .targets import ASSETS, SOURCES, icns_plan


def load_sources(source_dir: Path) -> dict[str, str]:
    return {name: (source_dir / filename).read_text(encoding="utf-8") for name, filename in SOURCES.items()}


def _png_entry_sizes(sizes: tuple[int, ...]) -> set[int]:
    """Sizes stored as PNG inside an .ico; the rest become 32-bit DIBs.

    Windows Vista and later read PNG-compressed entries, but several
    installer compilers only accept them for the 256 px image, so that is
    where the encoder uses PNG.
    """
    return {size for size in sizes if size >= 256}


def render_all(source_dir: Path) -> dict[str, bytes]:
    """Render every target file; returns ``relative path -> file bytes``."""
    sources = load_sources(source_dir)
    documents = {name: svgmod.parse_svg(text) for name, text in sources.items()}
    cache: dict[tuple[str, int], bytes] = {}

    def raster(name: str, size: int) -> bytes:
        key = (name, size)
        if key not in cache:
            cache[key] = svgmod.render(documents[name], size)
        return cache[key]

    outputs: dict[str, bytes] = {}
    for asset in ASSETS:
        if asset.kind == "png":
            for size in asset.sizes:
                path = asset.path.format(size=size)
                outputs[path] = containers.encode_png(size, size, raster(asset.source, size))
        elif asset.kind == "ico":
            entries = []
            png_sizes = _png_entry_sizes(asset.sizes)
            for size in asset.sizes:
                pixels = raster(asset.source, size)
                if size in png_sizes:
                    entries.append((size, containers.encode_png(size, size, pixels), "png"))
                else:
                    entries.append((size, pixels, "bmp"))
            outputs[asset.path] = containers.build_ico(entries)
        elif asset.kind == "icns":
            chunks = [(kind, containers.encode_png(size, size, raster(asset.source, size)))
                      for kind, size in icns_plan(asset.path)]
            outputs[asset.path] = containers.build_icns(chunks)
        elif asset.kind == "svg":
            outputs[asset.path] = sources[asset.source].replace("\r\n", "\n").encode("utf-8")
        else:
            raise ValueError(f"unknown asset kind {asset.kind!r}")
    return outputs


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_manifest(outputs: dict[str, bytes]) -> dict:
    entries = []
    for path in sorted(outputs):
        data = outputs[path]
        item: dict[str, object] = {"path": path, "bytes": len(data), "sha256": sha256(data)}
        if path.endswith(".png"):
            header = containers.read_png_header(data)
            item.update(kind="png", sizes=[header.width])
        elif path.endswith(".ico"):
            item.update(kind="ico", sizes=[entry.width for entry in containers.parse_ico(data)])
        elif path.endswith(".icns"):
            item.update(kind="icns", sizes=[containers.ICNS_TYPES[kind] for kind, _, _ in containers.parse_icns(data)])
        else:
            item.update(kind="svg", sizes=[])
        entries.append(item)
    return {
        "generator": "scripts/build_icons.py",
        "sources": sorted(SOURCES.values()),
        "file_count": len(entries),
        "total_bytes": sum(int(item["bytes"]) for item in entries),
        "files": entries,
    }


def manifest_bytes(outputs: dict[str, bytes]) -> bytes:
    return (json.dumps(build_manifest(outputs), indent=2, sort_keys=True) + "\n").encode("utf-8")


MANIFEST_NAME = "manifest.json"

#: Where the manifest goes once the tree is synced into a project root, so it
#: does not land next to the project's own files.
PROJECT_MANIFEST = "assets/icons-manifest.json"


def find_manifest(root: Path) -> Path:
    """Return the manifest path used by a generated tree or a synced project."""
    project = root / PROJECT_MANIFEST
    if project.exists():
        return project
    return root / MANIFEST_NAME


def write_tree(outputs: dict[str, bytes], out_dir: Path, manifest_rel: str = MANIFEST_NAME) -> list[str]:
    """Write the generated tree, returning the paths that changed."""
    changed = []
    for path, data in sorted(outputs.items()):
        target = out_dir / path
        if not target.exists() or target.read_bytes() != data:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            changed.append(path)
    manifest = manifest_bytes(outputs)
    target = out_dir / manifest_rel
    if not target.exists() or target.read_bytes() != manifest:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(manifest)
        changed.append(manifest_rel)
    return changed
