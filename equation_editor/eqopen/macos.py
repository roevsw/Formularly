"""macOS bundle registration artifacts for the ``formularly://`` URL scheme.

The app bundle's ``Info.plist`` declares the URL scheme, an exported UTI for
Formularly equation files (``com.formularly.equation``) and the document type
that maps ``.eqe``/``.fqeq`` files to the app with ``LSHandlerRank`` ``Owner``.
The Swift handler receives ``kAEGetURL`` events and hands the URL to the same
open dispatcher the command-line entry point uses; the AppleScript handler is
an equivalent for script-based wrappers. The same bundle runs on Apple Silicon
and Intel (build a universal binary with ``lipo``); no architecture-specific
registration is involved.
"""
from __future__ import annotations

import os
import plistlib
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Sequence

from .settings import atomic_write_text

BUNDLE_ID = "com.formularly.app"
URL_SCHEME = "formularly"
UTI = "com.formularly.equation"
PASTEBOARD_UTI = "org.formularly.equation"
PASTEBOARD_UTI_DESCRIPTION = "Formularly Equation Clipboard Payload"
URL_NAME = "com.formularly.app.url"
MIME_TYPE = "application/vnd.formularly.equation+json"
FILE_EXTENSIONS = ("eqe", "fqeq")
APP_VERSION = "0.4.1.0"
MINIMUM_SYSTEM = "11.0"


def build_info_plist(*, bundle_id: str = BUNDLE_ID, app_name: str = "Formularly",
                     executable: str = "Formularly", version: str = APP_VERSION,
                     minimum_system: str = MINIMUM_SYSTEM) -> Dict[str, Any]:
    return {
        "CFBundleName": app_name,
        "CFBundleDisplayName": app_name,
        "CFBundleIdentifier": bundle_id,
        "CFBundleExecutable": executable,
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": version,
        "CFBundleVersion": version,
        "CFBundleInfoDictionaryVersion": "6.0",
        "NSPrincipalClass": "NSApplication",
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": minimum_system,
        "LSMultipleInstancesProhibited": True,
        "CFBundleURLTypes": [
            {
                "CFBundleURLName": URL_NAME,
                "CFBundleTypeRole": "Viewer",
                "CFBundleURLSchemes": [URL_SCHEME],
            }
        ],
        "CFBundleDocumentTypes": [
            {
                "CFBundleTypeName": "Formularly Equation",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Owner",
                "LSItemContentTypes": [UTI],
            }
        ],
        "UTExportedTypeDeclarations": [
            {
                "UTTypeIdentifier": UTI,
                "UTTypeDescription": "Formularly Equation",
                "UTTypeConformsTo": ["public.data", "public.json"],
                "UTTypeTagSpecification": {
                    "public.filename-extension": list(FILE_EXTENSIONS),
                    "public.mime-type": [MIME_TYPE],
                },
            },
            {
                "UTTypeIdentifier": PASTEBOARD_UTI,
                "UTTypeDescription": PASTEBOARD_UTI_DESCRIPTION,
                "UTTypeConformsTo": ["public.data", "public.json"],
                "UTTypeTagSpecification": {},
            },
        ],
    }


def merge_info_plist(existing: Dict[str, Any], *, bundle_id: str = BUNDLE_ID,
                     app_name: str = "Formularly", executable: str = "Formularly",
                     version: str = APP_VERSION, minimum_system: str = MINIMUM_SYSTEM) -> Dict[str, Any]:
    """Merge the Formularly declarations into an existing Info.plist dictionary."""
    template = build_info_plist(bundle_id=bundle_id, app_name=app_name, executable=executable,
                                version=version, minimum_system=minimum_system)
    merged = dict(existing)
    for key in ("CFBundleName", "CFBundleDisplayName", "CFBundleIdentifier", "CFBundleExecutable",
                "CFBundlePackageType", "CFBundleShortVersionString", "CFBundleVersion",
                "CFBundleInfoDictionaryVersion", "NSPrincipalClass", "NSHighResolutionCapable",
                "LSMinimumSystemVersion", "LSMultipleInstancesProhibited"):
        merged.setdefault(key, template[key])

    url_types = [dict(item) for item in existing.get("CFBundleURLTypes", []) if isinstance(item, dict)]
    for entry in url_types:
        schemes = list(entry.get("CFBundleURLSchemes", []))
        if URL_SCHEME in schemes:
            break
    else:
        url_types.append(dict(template["CFBundleURLTypes"][0]))
    merged["CFBundleURLTypes"] = url_types

    doc_types = [dict(item) for item in existing.get("CFBundleDocumentTypes", []) if isinstance(item, dict)]
    for entry in doc_types:
        if UTI in entry.get("LSItemContentTypes", []):
            break
    else:
        doc_types.append(dict(template["CFBundleDocumentTypes"][0]))
    merged["CFBundleDocumentTypes"] = doc_types

    utis = [dict(item) for item in existing.get("UTExportedTypeDeclarations", []) if isinstance(item, dict)]
    for template_entry in template["UTExportedTypeDeclarations"]:
        for entry in utis:
            if entry.get("UTTypeIdentifier") == template_entry["UTTypeIdentifier"]:
                break
        else:
            utis.append(dict(template_entry))
    merged["UTExportedTypeDeclarations"] = utis
    return merged


def render_info_plist(**kwargs: Any) -> str:
    return plistlib.dumps(build_info_plist(**kwargs), fmt=plistlib.FMT_XML, sort_keys=False).decode("utf-8")


OPEN_URL_SWIFT = r"""// Formularly URL and document handler for macOS (AppKit).
//
// Register this file in the application target. The bundle declares the
// formularly:// scheme and the com.formularly.equation UTI in Info.plist, so
// LaunchServices delivers links opened from Word, PowerPoint, Mail, Notes or a
// browser to this delegate. The dispatcher is the same one the command-line
// entry point uses, which means a running instance is focused instead of
// starting a second copy.
import AppKit
import Foundation

final class OpenURLHandler: NSObject {
    static let shared = OpenURLHandler()

    func install() {
        NSAppleEventManager.shared().setEventHandler(
            self,
            andSelector: #selector(handleGetURL(_:withReplyEvent:)),
            forEventClass: AEEventClass(kInternetEventClass),
            andEventID: AEEventID(kAEGetURL)
        )
    }

    @objc func handleGetURL(_ event: NSAppleEventDescriptor, withReplyEvent reply: NSAppleEventDescriptor) {
        guard let value = event.paramDescriptor(forKeyword: keyDirectObject)?.stringValue,
              let url = URL(string: value) else { return }
        OpenURLHandler.dispatch(url)
    }

    static func dispatch(_ url: URL) {
        guard let scheme = url.scheme?.lowercased(), scheme == "formularly" else {
            NSLog("Formularly ignored unsupported URL scheme: %@", url.scheme ?? "(none)")
            return
        }
        guard url.absoluteString.count <= 4096 else { return }
        // The helper validates the token, forwards to a running instance over
        // its per-user socket and only then asks the window to show the panel
        // or a separate window, so a second copy never starts.
        OpenURLHandler.forwardToDispatcher(url)
    }

    private static func forwardToDispatcher(_ url: URL) {
        // The bundled command-line entry point validates the token, forwards to
        // an already-running instance over the per-user socket and only then
        // asks the app to show the panel or window.
        guard let helper = Bundle.main.url(forAuxiliaryExecutable: "formularly-open") else { return }
        let process = Process()
        process.executableURL = helper
        process.arguments = ["open", url.absoluteString]
        do { try process.run() } catch { NSLog("Formularly dispatcher failed: %@", String(describing: error)) }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        OpenURLHandler.shared.install()
    }

    func application(_ application: NSApplication, open urls: [URL]) {
        for url in urls { OpenURLHandler.dispatch(url) }
    }

    func application(_ sender: NSApplication, openFile filename: String) -> Bool {
        let url = URL(fileURLWithPath: filename)
        let ext = url.pathExtension.lowercased()
        guard ext == "eqe" || ext == "fqeq" else { return false }
        guard let helper = Bundle.main.url(forAuxiliaryExecutable: "formularly-open") else { return false }
        let process = Process()
        process.executableURL = helper
        process.arguments = ["open-file", filename]
        do { try process.run() } catch { return false }
        return true
    }
}
"""

APPLESCRIPT_HANDLER = r"""-- Formularly URL handler for script-based app wrappers.
-- Save as an application (Script Editor > File > Export > Application) and add
-- the formularly URL scheme in its Info.plist (see macos/Info.plist).
on open location theURL
    set helperPath to "/Applications/Formularly.app/Contents/MacOS/formularly-open"
    if theURL starts with "formularly:" then
        do shell script quoted form of helperPath & " open " & quoted form of theURL
    end if
end open location

on open theFiles
    set helperPath to "/Applications/Formularly.app/Contents/MacOS/formularly-open"
    repeat with aFile in theFiles
        do shell script quoted form of helperPath & " open " & quoted form of (POSIX path of aFile)
    end repeat
end open
"""

REGISTER_SH = r"""#!/bin/sh
# Registers the Formularly application bundle with LaunchServices so macOS
# routes formularly:// links and .eqe/.fqeq files to it. Run after copying the
# app to /Applications (no administrator rights are required for a per-user
# ~/Applications copy).
set -eu
APP="${1:-/Applications/Formularly.app}"
LSREGISTER="/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
PLIST="$APP/Contents/Info.plist"

if [ ! -f "$PLIST" ]; then
    echo "Info.plist not found at $PLIST" >&2
    exit 1
fi
/usr/bin/plutil -lint "$PLIST" >/dev/null
"$LSREGISTER" -f "$APP"
echo "Registered $APP with LaunchServices."
echo "URL scheme: formularly://  Document type: com.formularly.equation (.eqe, .fqeq)"
"""


OFFICE_APPLE_SCRIPT_FOLDERS = {
    "word": "Library/Application Scripts/com.microsoft.Word",
    "powerpoint": "Library/Application Scripts/com.microsoft.Powerpoint",
}
OFFICE_SUPPORT_FOLDER = "Library/Application Support/Formularly/Office"
WORD_STARTUP_CANDIDATES = (
    "Library/Group Containers/UBF8T346G9.Office/User Content.localized/Startup.localized/Word",
    "Library/Group Containers/UBF8T346G9.Office/User Content/Startup/Word",
    "Library/Application Support/Microsoft/Office/Word Startup",
)
POWERPOINT_ADDIN_CANDIDATES = (
    "Library/Group Containers/UBF8T346G9.Office/User Content.localized/Add-Ins.localized",
    "Library/Group Containers/UBF8T346G9.Office/User Content/Add-Ins",
)
OFFICE_FILES = {
    "word": ("FormularlyWord.applescript", "FormularlyClipboard.js"),
    "powerpoint": ("FormularlyPowerPoint.applescript", "FormularlyClipboard.js"),
}


def office_install_plan(home: "str | Path") -> Dict[str, str]:
    """Return the per-user folders the Office hooks are installed into."""
    # These are macOS folders: build them with '/' on every system.
    text = str(home)
    root = PurePosixPath(os.path.expanduser(text) if text.startswith("~") else text)
    return {
        "word_scripts": str(root / OFFICE_APPLE_SCRIPT_FOLDERS["word"]),
        "powerpoint_scripts": str(root / OFFICE_APPLE_SCRIPT_FOLDERS["powerpoint"]),
        "word_startup": str(root / WORD_STARTUP_CANDIDATES[0]),
        "word_startup_fallback": str(root / WORD_STARTUP_CANDIDATES[2]),
        "powerpoint_addins": str(root / POWERPOINT_ADDIN_CANDIDATES[0]),
        "powerpoint_addins_fallback": str(root / POWERPOINT_ADDIN_CANDIDATES[1]),
        "support": str(root / OFFICE_SUPPORT_FOLDER),
    }


def write_macos_artifacts(out_dir: "str | Path", *, bundle_id: str = BUNDLE_ID,
                          app_name: str = "Formularly", executable: str = "Formularly",
                          version: str = APP_VERSION,
                          minimum_system: str = MINIMUM_SYSTEM) -> List[Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written: List[Path] = []
    written.append(atomic_write_text(out / "Info.plist",
                                     render_info_plist(bundle_id=bundle_id, app_name=app_name,
                                                       executable=executable, version=version,
                                                       minimum_system=minimum_system), mode=0o644))
    written.append(atomic_write_text(out / "OpenURLHandler.swift", OPEN_URL_SWIFT, mode=0o644))
    written.append(atomic_write_text(out / "FormularlyURLHandler.applescript", APPLESCRIPT_HANDLER, mode=0o644))
    written.append(atomic_write_text(out / "register-macos.sh", REGISTER_SH, mode=0o755))
    return written
