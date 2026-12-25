"""Generate Formularly's icon files from the vector sources in assets/source/.

    python3 scripts/build_icons.py            # write assets/generated/
    python3 scripts/build_icons.py --check    # fail if the tree is stale
    python3 scripts/build_icons.py --list     # show what each file is for
    python3 scripts/build_icons.py --sync DIR # copy the tree into a project root

The script needs Pillow and numpy, and nothing else beyond the standard
library.  It writes PNG, ICO (32-bit DIB entries plus a PNG 256 px entry) and
ICNS containers itself, so the same command runs on Windows, macOS and Linux.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from iconkit import builder  # noqa: E402
from iconkit.targets import ASSETS  # noqa: E402

DEFAULT_SOURCE = ROOT / "assets" / "source"
DEFAULT_OUT = ROOT / "assets" / "generated"


def list_assets() -> int:
    print(f"{'file':<72} {'kind':<5} {'sizes'}")
    print("-" * 100)
    for asset in ASSETS:
        sizes = ", ".join(str(size) for size in asset.sizes) or "chunks"
        print(f"{asset.path:<72} {asset.kind:<5} {sizes}")
        if asset.note:
            print(f"{'':<72} {asset.note}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source", default=str(DEFAULT_SOURCE), help="directory holding the SVG sources")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="directory to write the generated tree into")
    parser.add_argument("--check", action="store_true", help="verify the tree matches the sources; write nothing")
    parser.add_argument("--list", action="store_true", help="print the asset table and exit")
    parser.add_argument("--sync", metavar="DIR", default=None,
                        help="copy the generated tree into DIR, a project root (app/, desktop/, office/, packaging/)")
    parser.add_argument("--quiet", action="store_true", help="only print errors")
    args = parser.parse_args(argv)

    if args.list:
        return list_assets()

    source_dir = Path(args.source)
    out_dir = Path(args.out)
    if not source_dir.is_dir():
        parser.error(f"source directory not found: {source_dir}")

    outputs = builder.render_all(source_dir)
    manifest = builder.manifest_bytes(outputs)

    if args.check:
        # A generated tree holds only icons; a project root that has been synced
        # holds the whole application, so unrelated files are not "extra".
        project_mode = ((out_dir / "app" / "manifest.webmanifest").exists()
                        and (out_dir / "equation_editor").is_dir())
        manifest_rel = builder.PROJECT_MANIFEST if project_mode else builder.MANIFEST_NAME
        stale = [path for path, data in sorted(outputs.items())
                 if not (out_dir / path).exists() or (out_dir / path).read_bytes() != data]
        manifest_path = out_dir / manifest_rel
        if not manifest_path.exists() or manifest_path.read_bytes() != manifest:
            stale.append(manifest_rel)
        listed = set(outputs) | {manifest_rel}
        extra = [] if project_mode else sorted(
            p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*")
            if p.is_file() and p.relative_to(out_dir).as_posix() not in listed)
        if stale or extra:
            for path in stale:
                print(f"stale:   {path}")
            for path in extra:
                print(f"extra:   {path}")
            print(f"{len(stale)} stale, {len(extra)} unexpected files in {out_dir}")
            return 1
        if not args.quiet:
            print(f"{len(outputs)} files in {out_dir} match the vector sources")
        return 0

    changed = builder.write_tree(outputs, out_dir)
    total = sum(len(data) for data in outputs.values()) + len(manifest)

    if args.sync:
        project = Path(args.sync)
        if not project.is_dir():
            parser.error(f"project directory not found: {project}")
        copied = builder.write_tree(outputs, project, manifest_rel=builder.PROJECT_MANIFEST)
        for name in builder.SOURCES.values():
            target = project / "assets" / "source" / name
            data = (source_dir / name).read_bytes()
            if not target.exists() or target.read_bytes() != data:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                copied.append(f"assets/source/{name}")
        if not args.quiet:
            for path in copied:
                print(f"synced {path}")
            print(f"{len(outputs)} files synced into {project} ({len(copied)} updated)")

    if not args.quiet:
        for path in changed:
            print(f"wrote {path}")
        print(f"{len(outputs)} files, {total} bytes in {out_dir} ({len(changed)} written)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
