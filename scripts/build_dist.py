"""Build the installable packages in dist/ from the sources in office/ and integrations/."""
from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


def _files(folder: Path):
    return sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts)


def _zip(out: Path, entries: list[tuple[Path, str]]) -> None:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for src, name in entries:
            z.write(src, name)
    print(f"{out.relative_to(ROOT).as_posix()}  {len(entries)} files")


def main() -> None:
    DIST.mkdir(exist_ok=True)
    office = ROOT / "office"
    shared = [(p, "shared/" + p.relative_to(office / "shared").as_posix()) for p in _files(office / "shared")]
    for host in ("word", "powerpoint"):
        addin = office / f"{host}-addin"
        own = [(p, p.relative_to(addin).as_posix()) for p in _files(addin)]
        _zip(DIST / f"formularly-{host}-addin.zip", own + shared)
    both = [(p, p.relative_to(ROOT).as_posix())
            for sub in ("word-addin", "powerpoint-addin", "shared") for p in _files(office / sub)]
    _zip(DIST / "formularly-office-addins.zip", both)
    lo = ROOT / "integrations" / "libreoffice"
    _zip(DIST / "formularly-libreoffice.oxt", [(p, p.relative_to(lo).as_posix()) for p in _files(lo)])


if __name__ == "__main__":
    main()
