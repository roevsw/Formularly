"""The list of icon files every Formularly target consumes.

Each entry names the file the rest of the project (or a platform installer)
expects, the vector source it is cut from, and the pixel sizes it holds.
The ``note`` text is printed by ``build_icons.py list`` and reused in the
manifest, so the table doubles as the wiring reference.
"""
from __future__ import annotations

from dataclasses import dataclass, field

APP_SIZES = (16, 24, 32, 48, 64, 128, 256, 512)
PWA_SIZES = (72, 96, 128, 144, 152, 192, 256, 384, 512)
OFFICE_SIZES = (16, 32, 64, 80)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


@dataclass(frozen=True)
class Asset:
    kind: str                 # "png", "ico", "icns" or "svg"
    source: str               # "mark" or "eqe"
    path: str                 # relative to the generated root; may hold {size}
    sizes: tuple[int, ...] = ()
    note: str = ""
    extra: dict = field(default_factory=dict)


#: Source files in assets/source/.
SOURCES = {
    "mark": "formularly-mark.svg",
    "eqe": "formularly-eqe.svg",
}

#: Every generated file, in the order the documentation lists them.
ASSETS: tuple[Asset, ...] = (
    # --- Web app / PWA -----------------------------------------------------
    Asset("png", "mark", "app/assets/icons/icon-{size}.png", PWA_SIZES,
          "PWA and web manifest icons (192 and 512 are listed in app/manifest.webmanifest)"),
    Asset("png", "mark", "app/assets/icons/apple-touch-icon-180.png", (180,),
          "Home screen icon for iOS/iPadOS (<link rel=\"apple-touch-icon\">)"),
    Asset("png", "mark", "app/assets/icons/favicon-32.png", (32,),
          "PNG favicon for browsers without .ico support"),
    Asset("ico", "mark", "app/favicon.ico", (16, 32, 48),
          "Legacy favicon for /favicon.ico requests"),
    Asset("svg", "mark", "app/assets/icons/formularly-mark.svg", (),
          "Vector mark for <link rel=\"icon\" type=\"image/svg+xml\">"),

    # --- Desktop wrapper (electron-builder reads desktop/build) ------------
    Asset("ico", "mark", "desktop/build/icon.ico", ICO_SIZES,
          "Windows executable, shortcut and NSIS installer icon (win.icon)"),
    Asset("icns", "mark", "desktop/build/icon.icns", (),
          "macOS bundle icon (mac.icon); CfBundleIconFile formularly.icns"),
    Asset("png", "mark", "desktop/build/icon.png", (512,),
          "Generic window/taskbar icon and Linux fallback"),
    Asset("png", "mark", "desktop/build/icons/{size}x{size}.png", APP_SIZES,
          "Linux icon theme directory that electron-builder installs into hicolor"),

    # --- Office task pane add-ins ------------------------------------------
    Asset("png", "mark", "office/word-addin/assets/icon-{size}.png", OFFICE_SIZES,
          "Word manifest IconUrl, HighResolutionIconUrl and ribbon button images"),
    Asset("png", "mark", "office/powerpoint-addin/assets/icon-{size}.png", OFFICE_SIZES,
          "PowerPoint manifest IconUrl, HighResolutionIconUrl and ribbon button images"),

    # --- .eqe document type ------------------------------------------------
    Asset("ico", "eqe", "packaging/windows/formularly-eqe.ico", ICO_SIZES,
          "DefaultIcon for the .eqe ProgID and the Open With dialog"),
    Asset("png", "eqe", "packaging/windows/formularly-eqe-256.png", (256,),
          "256 px preview for stores and file-picker thumbnails"),
    Asset("icns", "eqe", "packaging/macos/formularly-eqe.icns", (),
          "CFBundleTypeIconFile for the .eqe document type"),
    Asset("png", "eqe", "packaging/linux/hicolor/{size}x{size}/mimetypes/application-x-formularly-eqe.png", APP_SIZES,
          "MIME icon for application/x-formularly-eqe (shared-mime-info naming)"),

    # --- Platform application icons ---------------------------------------
    Asset("ico", "mark", "packaging/windows/formularly.ico", ICO_SIZES,
          "Start menu shortcut and uninstaller icon for a per-user install"),
    Asset("icns", "mark", "packaging/macos/formularly.icns", (),
          "Formularly.app/Contents/Resources/formularly.icns"),
    Asset("png", "mark", "packaging/linux/hicolor/{size}x{size}/apps/formularly.png", APP_SIZES,
          "application icon for the hicolor theme (Icon=formularly in the .desktop entry)"),

    # --- Windows installer payload ----------------------------------------
    Asset("ico", "mark", "scripts/windows/payload/formularly.ico", ICO_SIZES,
          "Application icon copied into the install folder by scripts/windows/install.ps1"),
)

#: ICNS chunks written for each container kind, and the pixel size per chunk.
ICNS_PLAN = {
    "app": (("icp4", 16), ("icp5", 32), ("icp6", 64), ("ic07", 128), ("ic08", 256),
            ("ic09", 512), ("ic10", 1024), ("ic11", 32), ("ic12", 64), ("ic13", 256), ("ic14", 512)),
    "document": (("icp4", 16), ("icp5", 32), ("icp6", 64), ("ic07", 128), ("ic08", 256), ("ic09", 512)),
}


def icns_plan(path: str) -> tuple[tuple[str, int], ...]:
    return ICNS_PLAN["document"] if "eqe" in path else ICNS_PLAN["app"]
