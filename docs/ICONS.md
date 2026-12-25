# Formularly icons and document artwork

These are the icons shipped with Formularly 0.4.1.0.

Every icon Formularly ships — the application tile, the `.eqe` document icon
and the Office add-in buttons — is cut from two small SVG files. Nothing is
drawn by hand at each size, and no binary source artwork is kept in the
repository.

## Contents

| Path | What it is |
|---|---|
| `assets/source/formularly-mark.svg` | Vector master of the application mark (512-unit design square) |
| `assets/source/formularly-eqe.svg` | Vector master of the `.eqe` document icon |
| `scripts/iconkit/svg.py` | Rasteriser for the SVG subset the masters use |
| `scripts/iconkit/containers.py` | PNG, ICO and ICNS encoders and parsers |
| `scripts/iconkit/targets.py` | The list of files every target consumes |
| `scripts/iconkit/builder.py` | Turns the sources into the file tree and its manifest |
| `scripts/iconkit/checks.py` | Structure, appearance, contrast, fidelity and wiring checks |
| `scripts/build_icons.py` | Command line: generate, check, list, sync into a project |
| `scripts/check_icons.py` | Command line: full validation report |
| `scripts/extract_mark_svg.py` | Rebuilds the two masters from `app/assets/fonts/STIXTwoMath-Regular.ttf` |
| `scripts/make_icon_sheet.py` | Draws `docs/icon-sheet.png`, a contact sheet of every size on light and dark surfaces |
| `assets/generated/` | Every generated file, laid out exactly as it sits in the project, plus `manifest.json` |
| `tests/test_icon_pipeline.py` | Unit and integration checks for the pipeline |

![Icon contact sheet](icon-sheet.png)

## The mark

The proportions come from the application header (`.brand-mark` in
`app/styles/main.css`): a 38 px tile with an 11 px corner radius, a 140°
gradient and a 1 px inset highlight, carrying the `e^{iπ}` wordmark in STIX
Two Math at 24 px with a 10 px superscript.

Scaled to the 512-unit design square that is:

| Part | Value |
|---|---|
| Tile | rounded rectangle, corner radius 148.2 (11/38 of the side) |
| Gradient | 140°, `#2f63e8` → `#1741a8` at 70 % → `#0d2c7a`, user space (24.35, −20.18) → (487.65, 532.18) |
| Highlight | white at 25 % over the top 13.47 units, clipped to the tile |
| Wordmark | STIX Two Math outlines, white: `e` at 320 units on baseline 337.8, `iπ` at 133 units on baseline 251.5 |

Two details matter for small sizes:

- **Optical weight.** Below 48 px the glyph coverage is raised to the power
  0.72 (`data-weight="optical"` on the glyph group), which thickens the
  strokes by a fraction of a pixel so `e^{iπ}` still reads in a 16 px title
  bar or ribbon button.
- **Contrast.** White on the three gradient stops measures 5.16 : 1,
  8.91 : 1 and 12.66 : 1; the document glyph `#1b47b3` on the white page
  measures 8.08 : 1. All clear the 4.5 : 1 threshold for normal text.

The generated files in the project are the generator's own output, so the
512 px, 192 px, 80 px and 32 px icons the application ships match the
generated renders with a mean channel difference of 0.00/255.

The masters are ordinary SVG: rendered with cairosvg, an independent
renderer, they agree with the built-in rasteriser to 0.63/255 (mark) and
0.30/255 (document icon) mean channel difference at 512 px.

## The document icon

A white page with a folded top-right corner in the brand gradient, carrying
the same wordmark in `#1b47b3`. The page outline is a single path with
quarter-circle corners; the fold is a separate light triangle so it stays
visible at 16 px.

## Generated files

Run `python3 scripts/build_icons.py --list` for the table; the same list is
in `scripts/iconkit/targets.py`.

| Generated path | Format | Sizes | Used by |
|---|---|---|---|
| `app/assets/icons/icon-{72,96,128,144,152,192,256,384,512}.png` | PNG | 72–512 | PWA and web manifest (`192` and `512` are the two listed in `app/manifest.webmanifest`); `README.md` logo |
| `app/assets/icons/apple-touch-icon-180.png` | PNG | 180 | iOS/iPadOS home screen |
| `app/assets/icons/favicon-32.png` | PNG | 32 | Browsers that prefer PNG favicons |
| `app/favicon.ico` | ICO | 16, 32, 48 | `/favicon.ico` requests |
| `app/assets/icons/formularly-mark.svg` | SVG | vector | `<link rel="icon" type="image/svg+xml">` |
| `desktop/build/icon.ico` | ICO | 16–256 | Windows icon source for the MSI, shortcuts and uninstaller |
| `desktop/build/icon.icns` | ICNS | 16–1024 | macOS bundle icon (`CFBundleIconFile`) |
| `desktop/build/icon.png` | PNG | 512 | Generic desktop icon source |
| `desktop/build/icons/{16x16…512x512}.png` | PNG | 16–512 | Linux icon sizes mirrored into the desktop hicolor theme |
| `office/word-addin/assets/icon-{16,32,64,80}.png` | PNG | 16–80 | Word manifest `IconUrl`, `HighResolutionIconUrl`, ribbon `Icon.*` |
| `office/powerpoint-addin/assets/icon-{16,32,64,80}.png` | PNG | 16–80 | PowerPoint manifest, same roles |
| `packaging/windows/formularly.ico` | ICO | 16–256 | Start menu shortcut, uninstaller |
| `packaging/windows/formularly-eqe.ico` | ICO | 16–256 | `DefaultIcon` for the `.eqe` ProgID |
| `packaging/windows/formularly-eqe-256.png` | PNG | 256 | File pickers and stores that want a single preview |
| `packaging/macos/formularly.icns` | ICNS | 16–1024 | `Formularly.app/Contents/Resources/formularly.icns` |
| `packaging/macos/formularly-eqe.icns` | ICNS | 16–512 | `CFBundleTypeIconFile` for `.eqe` |
| `packaging/linux/hicolor/{16x16…512x512}/apps/formularly.png` | PNG | 16–512 | hicolor application icon (`Icon=formularly`) |
| `packaging/linux/hicolor/{16x16…512x512}/mimetypes/application-x-formularly-eqe.png` | PNG | 16–512 | MIME icon named after the shared-mime-info type |
| `scripts/windows/payload/formularly.ico` | ICO | 16–256 | Application icon copied into the install folder by `scripts/windows/install.ps1` |

`assets/generated/manifest.json` lists every file with its byte size, pixel
sizes and SHA-256 digest; after `--sync` the same data lands in
`assets/icons-manifest.json` in the project root.

## Container details

**ICO** — 32-bit entries. Sizes below 256 are stored as bottom-up DIBs with
an all-zero AND mask (the alpha channel carries transparency); the 256 px
entry is PNG compressed. That is the combination every current Windows
version reads and the one installer compilers accept.

**ICNS** — PNG chunks: `icp4` 16, `icp5` 32, `icp6` 64, `ic07` 128, `ic08`
256, `ic09` 512, `ic10` 1024, plus the Retina aliases `ic11` (16@2x), `ic12`
(32@2x), `ic13` (128@2x) and `ic14` (256@2x). Document icons stop at `ic09`.
No `iconutil` or `sips` is involved, so the same command runs on Linux and
Windows.

**PNG** — 8-bit RGBA, non-interlaced, Sub filter per row when it helps.
Encoded with `zlib` and `struct` only.

## Wiring

### Web app

`app/index.html` currently links the 192 px PNG. The wider set can be wired
in with:

```html
<link rel="icon" href="./favicon.ico" sizes="16x16 32x32 48x48">
<link rel="icon" type="image/svg+xml" href="./assets/icons/formularly-mark.svg">
<link rel="icon" type="image/png" href="./assets/icons/icon-192.png">
<link rel="apple-touch-icon" sizes="180x180" href="./assets/icons/apple-touch-icon-180.png">
```

`app/manifest.webmanifest` needs no change: both listed icons keep their
paths and pixel sizes, and `app/sw.js` precaches the same two files.

### Desktop shell resources

`desktop/build` holds the desktop icon resources generated from the icon
sources; the platform packages copy them from `packaging/` and `scripts/windows/payload`:

```json
{
  "build": {
    "win": { "icon": "build/icon.ico" },
    "mac": { "icon": "build/icon.icns" },
    "linux": { "icon": "build/icons", "category": "Education" },
    "nsis": { "installerIcon": "build/icon.ico", "uninstallerIcon": "build/icon.ico" }
  }
}
```

The native window host itself is built from `native/crates/formularly-window`; the desktop shell reads the same generated icons.
`build/icons/` holds 16, 24, 32, 48, 64, 128, 256 and 512 px; the 256 px ICO
entry is what NSIS and the Windows shell ask for.

### Windows per-user install

```powershell
# Shortcuts
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut("$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Formularly.lnk")
$link.IconLocation = "$install\packaging\windows\formularly.ico,0"
$link.Save()

# .eqe file type and its icon
New-Item -Path 'HKCU:\Software\Classes\Formularly.Equation' -Force | Out-Null
Set-ItemProperty -Path 'HKCU:\Software\Classes\Formularly.Equation' -Name '(default)' -Value 'Formularly equation'
New-Item -Path 'HKCU:\Software\Classes\Formularly.Equation\DefaultIcon' -Force | Out-Null
Set-ItemProperty -Path 'HKCU:\Software\Classes\Formularly.Equation\DefaultIcon' -Name '(default)' -Value "$install\packaging\windows\formularly-eqe.ico,0"
New-Item -Path 'HKCU:\Software\Classes\.eqe' -Force | Out-Null
Set-ItemProperty -Path 'HKCU:\Software\Classes\.eqe' -Name '(default)' -Value 'Formularly.Equation'
```

Run `ie4uinit.exe -show` or restart Explorer to refresh the icon cache after
changing an association.

### macOS bundle

```
Formularly.app/Contents/Info.plist     CFBundleIconFile = formularly
Formularly.app/Contents/Resources/formularly.icns      <- packaging/macos/formularly.icns
Informal document type entry:          CFBundleTypeIconFile = formularly-eqe
```

The extension is optional in both keys; `CFBundleIconFile` accepts
`formularly` or `formularly.icns`.

### Linux (freedesktop)

```bash
install -Dm644 packaging/linux/hicolor/256x256/apps/formularly.png \
  "${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps/formularly.png"
install -Dm644 packaging/linux/hicolor/256x256/mimetypes/application-x-formularly-eqe.png \
  "${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/mimetypes/application-x-formularly-eqe.png"
gtk-update-icon-cache -f -t "${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor"
```

Repeat for each directory under `packaging/linux/hicolor/`. The MIME icon
file name must match the type name in the shared-mime-info XML
(`application/x-formularly-eqe`); the `.desktop` entry only needs
`Icon=formularly`.

### Office add-ins

The Word and PowerPoint manifests already point at
`https://localhost:8443/office/<host>-addin/assets/icon-{16,32,64,80}.png`.
The regenerated files keep those names, paths and pixel sizes, so the task
pane server serves them without any change: `IconUrl` is the 32 px image,
`HighResolutionIconUrl` the 64 px one, and the four ribbon buttons use 16,
32, 64 and 80 px.

## Regenerating and checking

```bash
python3 scripts/build_icons.py              # write assets/generated/
python3 scripts/build_icons.py --check      # exit 1 when anything is stale
python3 scripts/build_icons.py --list       # print the asset table
python3 scripts/build_icons.py --sync ../../  # copy into a project root
python3 scripts/check_icons.py              # full validation report
python3 scripts/make_icon_sheet.py          # redraw docs/icon-sheet.png
python3 -m unittest tests.test_icon_pipeline -v
```

`--sync` copies the generated files over a project root and also writes
`assets/source/*.svg` and `assets/icons-manifest.json` there, so the command
can be re-run on any machine and always reproduces the same bytes.

A Makefile target pair keeps it alongside the other build steps:

```make
icons:
	$(PYTHON) scripts/build_icons.py

check-icons:
	$(PYTHON) scripts/check_icons.py
```

Prerequisites: Python 3.10 or newer, Pillow and numpy. `extract_mark_svg.py`
additionally needs fontTools, which is already a project dependency. The
rasteriser and the container writers are self-contained, so no Cairo, rsvg,
`iconutil`, `icotool` or ImageMagick is needed on the machine that builds
the icons.

## What the checks cover

`python3 scripts/check_icons.py` runs 121 checks:

- every listed file exists, its SHA-256 and byte size match `manifest.json`,
  and no unexpected file sits in the generated tree;
- the manifest header (file count, generator name, source names) and every
  recorded pixel-size list match the files and containers;
- every PNG has an 8-bit RGBA IHDR, is square, and its name matches the
  pixel size;
- every ICO parses, holds the planned sizes, stores 256 px as PNG and the
  rest as 32-bit DIBs, and Pillow reads every image back;
- every ICNS parses, carries the planned chunk types, and each chunk decodes
  at the right size;
- the mark has transparent corners, a blue field covering at least 75 % of
  opaque pixels and a white glyph between 0.4 % and 12 % of the tile;
- the document icon has a white page and a blue glyph;
- contrast ratios clear 4.5 : 1 for the glyph on every gradient stop and on
  the white page;
- the generated renders stay within the fidelity limits against the icons
  the project already ships;
- `app/manifest.webmanifest`, `app/index.html` and both Office manifests
  reference files that exist at the sizes they declare;
- the copies in `app/`, `desktop/`, `office/`, `packaging/` and `scripts/`
  are byte-identical to the generated tree, and no icon file outside the
  manifest exists in those folders;
- the Linux install and AppImage scripts and the Windows installer payload
  read their icons from the generated tree;
- regenerating from the sources reproduces the tree byte for byte.

`tests/test_icon_pipeline.py` adds 43 tests: PNG round trip, ICO and ICNS
directory parsing and rejection of malformed input, the rasteriser's corner
radius, gradient direction, even-odd counters and curve flattening, source
files being plain vectors, determinism, manifest digests, header fields and
container sizes, the command line modes (list, check, stale file, unexpected
file, synced project), manifest tampering and the project wiring checks
(copies, wiring, unaccounted files).
