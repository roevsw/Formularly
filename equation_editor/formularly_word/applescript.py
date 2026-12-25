"""macOS AppleScript and clipboard-hook generator and checker.

The generated ``FormularlyWord.applescript`` and
``FormularlyPowerPoint.applescript`` are installed in
``~/Library/Application Scripts/com.microsoft.Word/`` and
``~/Library/Application Scripts/com.microsoft.Powerpoint/``. They provide the
handlers called by the generated VBA templates through ``AppleScriptTask``:

* ``httpPostFile`` / ``temporaryFolder`` / ``openURL`` for the automation
  endpoints;
* ``editSession`` to create an editing session on the local Formularly
  service, open the editor and wait for the Update/Cancel result;
* ``readClipboard`` to read a Formularly equation from the macOS pasteboard
  through the companion JXA helper ``FormularlyClipboard.js``.

Run from Script Editor, a Script Menu item or as an applet, the script also
accepts ``formularly://`` URLs and ``.eqe``/``.json`` payload files, stages the
payload through the local service and triggers the template shortcut.

Word 2016 and later for Mac no longer runs external ``do Visual Basic`` or
``run VB macro`` calls, so the hooks drive the in-process templates.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List

from . import protocol as PR

DEFAULT_SERVICE = PR.SERVICE_DEFAULT

_SCRIPT = r'''-- Formularly hook for Microsoft __TARGET_NAME__ on macOS.
-- Install into ~/Library/Application Scripts/__BUNDLE__/ together with
-- FormularlyClipboard.js. The generated VBA template calls these handlers
-- through AppleScriptTask.
--
-- Handlers:
--   httpPostFile(url|bodyPath)   POST a JSON request file, return the manifest
--   temporaryFolder("")          writable folder for request files
--   openURL(url)                 open a formularly:// or editor address
--   editSession(params)          open an equation in an editing session and
--                                wait for Update or Cancel; returns a manifest
--                                with payload_json when the equation changed
--   readClipboard(params)        read the Formularly pasteboard payload

property serviceURL : "__SERVICE__"
property protocolVersion : "__PROTOCOL__"
property targetHost : "__TARGET__"
property officeBundleID : "__BUNDLE__"
property clipboardHelper : "__CLIPBOARD__"
property scriptFileName : "__SCRIPT__"
property pasteboardType : "__PASTEBOARD__"
property sessionEndpoint : "__EP_SESSION__"
property handoffEndpoint : "__EP_HANDOFF__"
property stageEndpoint : "__EP_STAGE__"
property healthEndpoint : "__EP_HEALTH__"
property shortcutInsertInline : "i"
property shortcutInsertDisplay : "d"
property shortcutInsertNumbered : "n"
property shortcutEditSelected : "e"
property shortcutReplaceSelected : "r"

-- VBA AppleScriptTask: POST the JSON body file to a service URL.
on httpPostFile(paramString)
    set oldDelims to AppleScript's text item delimiters
    set AppleScript's text item delimiters to "|"
    set parts to text items of paramString
    set AppleScript's text item delimiters to oldDelims
    if (count of parts) < 2 then return ""
    set targetURL to item 1 of parts
    set bodyPath to item 2 of parts
    try
        set responseText to do shell script "/usr/bin/curl -sS --max-time 60 -X POST -H 'Content-Type: application/json; charset=utf-8' --data-binary @" & quoted form of bodyPath & " " & quoted form of targetURL
        return responseText
    on error errMsg
        return protocolVersion & linefeed & "ok=0" & linefeed & "error=" & errMsg
    end try
end httpPostFile

-- VBA AppleScriptTask: a writable temporary folder for request files.
on temporaryFolder(paramString)
    try
        return POSIX path of (path to temporary items)
    on error
        return "/tmp/"
    end try
end temporaryFolder

-- VBA AppleScriptTask: open a formularly:// or editor address.
on openURL(urlText)
    try
        do shell script "/usr/bin/open " & quoted form of urlText
        return "ok"
    on error errMsg
        return "error=" & errMsg
    end try
end openURL

-- VBA AppleScriptTask: create an editing session for the equation payload and
-- wait until the editor reports Update or Cancel.
-- Parameter: serviceURL|payloadPath|equationId|rev|mode|host|timeoutSeconds
on editSession(paramString)
    set oldDelims to AppleScript's text item delimiters
    set AppleScript's text item delimiters to "|"
    set parts to text items of paramString
    set AppleScript's text item delimiters to oldDelims
    if (count of parts) < 7 then return my sessionError("The editing session request is incomplete.")
    set baseURL to item 1 of parts
    if baseURL ends with "/" then set baseURL to text 1 thru -2 of baseURL
    set payloadPath to item 2 of parts
    set equationId to item 3 of parts
    set revText to item 4 of parts
    set openMode to item 5 of parts
    set hostTag to item 6 of parts
    set timeoutSeconds to (item 7 of parts) as integer
    if timeoutSeconds < 5 then set timeoutSeconds to 5
    if revText is "" then set revText to "1"
    try
        set payloadText to read (POSIX file payloadPath) as «class utf8»
    on error errMsg
        return my sessionError("Cannot read the equation payload: " & errMsg)
    end try
    if payloadText is "" then return my sessionError("The equation payload is empty.")
    set tokenResponse to ""
    try
        set tokenResponse to do shell script "/usr/bin/curl -sS --max-time 15 " & quoted form of (baseURL & handoffEndpoint)
    on error errMsg
        return my sessionError("Formularly is not reachable at " & baseURL & ": " & errMsg)
    end try
    set authToken to my jsonStringValue(tokenResponse, "token")
    if authToken is "" then return my sessionError("Formularly did not return a session token: " & tokenResponse)
    set tempFolder to POSIX path of (path to temporary items)
    if tempFolder does not end with "/" then set tempFolder to tempFolder & "/"
    set bodyPath to tempFolder & "formularly-session-" & equationId & ".json"
    set bodyText to "{""payload"":" & payloadText & ",""equationId"":""" & equationId & """,""rev"":" & revText & ",""mode"":""" & openMode & """,""host"":""" & hostTag & """,""response_format"":""manifest""}"
    if not my writeUTF8File(bodyPath, bodyText) then return my sessionError("Cannot write the editing session request.")
    set sessionManifest to ""
    try
        set sessionManifest to do shell script "/usr/bin/curl -sS --max-time 30 -X POST -H " & quoted form of ("Authorization: Bearer " & authToken) & " -H 'Content-Type: application/json; charset=utf-8' --data-binary @" & quoted form of bodyPath & " " & quoted form of (baseURL & sessionEndpoint)
    on error errMsg
        return my sessionError("Formularly could not create the editing session: " & errMsg)
    end try
    if my manifestValue(sessionManifest, "ok") is not "1" then return sessionManifest
    set sessionId to my manifestValue(sessionManifest, "session_id")
    set windowURL to my manifestValue(sessionManifest, "window_url")
    if sessionId is "" or windowURL is "" then return my sessionError("Formularly returned an incomplete editing session.")
    try
        do shell script "/usr/bin/open " & quoted form of windowURL
    on error errMsg
        return my sessionError("Could not open the Formularly editor: " & errMsg)
    end try
    set deadline to (current date) + timeoutSeconds
    repeat
        set resultManifest to ""
        try
            set resultManifest to do shell script "/usr/bin/curl -sS --max-time 15 " & quoted form of (baseURL & sessionEndpoint & "/" & sessionId & "/result?format=manifest")
        on error errMsg
            return my sessionError("The Formularly service stopped while waiting for the edited equation: " & errMsg)
        end try
        if resultManifest contains "ready=1" then return resultManifest
        if my manifestValue(resultManifest, "ok") is "0" then return resultManifest
        if (current date) > deadline then return my sessionError("Formularly did not finish the equation in time. Choose Update or Cancel in Formularly and try again.")
        delay 0.4
    end repeat
end editSession

-- VBA AppleScriptTask: read the Formularly equation from the macOS pasteboard.
-- The companion FormularlyClipboard.js writes the payload JSON and returned
-- picture files into a temporary folder and prints a manifest.
on readClipboard(paramString)
    try
        set outFolder to POSIX path of (path to temporary items)
        if outFolder does not end with "/" then set outFolder to outFolder & "/"
        set outFolder to outFolder & "formularly-clipboard-" & (random number from 100000 to 999999)
        do shell script "/bin/mkdir -p " & quoted form of outFolder
        set homePath to POSIX path of (path to home folder)
        set helperPath to homePath & "Library/Application Scripts/" & officeBundleID & "/" & clipboardHelper
        set manifestText to do shell script "/usr/bin/osascript -l JavaScript " & quoted form of helperPath & " read " & quoted form of outFolder
        return manifestText
    on error errMsg
        return my sessionError("The Formularly clipboard helper is not installed in ~/Library/Application Scripts/" & officeBundleID & "/: " & errMsg)
    end try
end readClipboard

on sessionError(messageText)
    return protocolVersion & linefeed & "ok=0" & linefeed & "action=edit-session" & linefeed & "error=" & messageText
end sessionError

on writeUTF8File(filePath, textValue)
    set fileRef to open for access (POSIX file filePath) with write permission
    try
        set eof of fileRef to 0
        write textValue to fileRef as «class utf8»
        close access fileRef
        return true
    on error errMsg
        try
            close access fileRef
        end try
        return false
    end try
end writeUTF8File

on manifestValue(manifestText, keyName)
    set textValue to manifestText as string
    set oldDelims to AppleScript's text item delimiters
    set AppleScript's text item delimiters to linefeed
    set lines to text items of textValue
    set AppleScript's text item delimiters to oldDelims
    set prefix to keyName & "="
    repeat with oneLine in lines
        set lineText to oneLine as string
        if lineText starts with prefix then return text ((length of prefix) + 1) thru -1 of lineText
    end repeat
    return ""
end manifestValue

on jsonStringValue(jsonText, keyName)
    set textValue to jsonText as string
    set q to quote
    set needle to q & keyName & q & ":" & q
    set needleLength to length of needle
    set startPos to offset of needle in textValue
    if startPos is 0 then
        set needle2 to q & keyName & q & ": " & q
        set needleLength to length of needle2
        set startPos to offset of needle2 in textValue
        if startPos is 0 then return ""
    end if
    set valueStart to startPos + needleLength
    set tailText to text valueStart thru -1 of textValue
    set endPos to offset of q in tailText
    if endPos is 0 then return ""
    if endPos is 1 then return ""
    return text 1 thru (endPos - 1) of tailText
end jsonStringValue

-- Script Menu / osascript entry point.
on run argv
    if (count of argv) = 0 then
        return my chooseAction()
    end if
    return my handleArgument(item 1 of argv)
end run

on open theFiles
    repeat with aFile in theFiles
        my stageFileAndTrigger(POSIX path of aFile)
    end repeat
end open

on open location theURL
    my handleURL(theURL)
end open location

on handleArgument(argText)
    set textValue to argText as string
    if textValue starts with "formularly://" then
        return my handleURL(textValue)
    end if
    return my stageFileAndTrigger(textValue)
end handleArgument

on handleURL(urlText)
    try
        do shell script "/usr/bin/open " & quoted form of urlText
        return "ok"
    on error errMsg
        return my reportError(errMsg)
    end try
end handleURL

on stageFileAndTrigger(filePath)
    try
        set payloadText to read (POSIX file filePath) as «class utf8»
    on error errMsg
        return my reportError("Cannot read " & filePath & ": " & errMsg)
    end try
    set bodyText to "{""protocol"":""" & protocolVersion & """,""action"":""stage"",""host"":""" & targetHost & """,""slot"":""default"",""payload"":" & payloadText & "}"
    set tempFolder to POSIX path of (path to temporary items)
    if tempFolder does not end with "/" then set tempFolder to tempFolder & "/"
    set bodyPath to tempFolder & "formularly-stage.json"
    if not my writeUTF8File(bodyPath, bodyText) then return my reportError("Cannot write the staging request.")
    set targetURL to serviceURL & stageEndpoint
    try
        set responseText to do shell script "/usr/bin/curl -sS --max-time 60 -X POST -H 'Content-Type: application/json; charset=utf-8' --data-binary @" & quoted form of bodyPath & " " & quoted form of targetURL
    on error errMsg
        return my reportError("The Formularly service is not reachable at " & serviceURL & ": " & errMsg)
    end try
    if responseText does not contain "ok=1" then
        return my reportError("Formularly did not stage the equation: " & responseText)
    end if
    return my pressAction()
end stageFileAndTrigger

on pressAction()
    if targetHost is "powerpoint" then
        return "ok"
    end if
    return my pressShortcut(shortcutInsertInline)
end pressAction

on pressShortcut(theKey)
    try
        tell application "Microsoft Word" to activate
        delay 0.3
        tell application "System Events"
            tell process "Microsoft Word"
                set frontmost to true
                keystroke theKey using {option down, command down}
            end tell
        end tell
        return "ok"
    on error errMsg
        return "The equation is staged. Run the Formularly command in Word (Option+Command+" & my upperKey(theKey) & "). System Events reported: " & errMsg
    end try
end pressShortcut

on upperKey(theKey)
    if theKey = "i" then return "I"
    if theKey = "d" then return "D"
    if theKey = "n" then return "N"
    if theKey = "e" then return "E"
    if theKey = "r" then return "R"
    return theKey
end upperKey

on chooseAction()
    set choices to {"Insert staged equation inline", "Insert display equation", "Insert numbered equation", "Edit selected equation", "Replace selected equation"}
    set picked to choose from list choices default items {"Insert staged equation inline"}
    if picked is false then return ""
    set choiceText to item 1 of picked
    if choiceText = "Insert staged equation inline" then
        return my pressShortcut(shortcutInsertInline)
    end if
    if choiceText = "Insert display equation" then
        return my pressShortcut(shortcutInsertDisplay)
    end if
    if choiceText = "Insert numbered equation" then
        return my pressShortcut(shortcutInsertNumbered)
    end if
    if choiceText = "Edit selected equation" then
        return my pressShortcut(shortcutEditSelected)
    end if
    return my pressShortcut(shortcutReplaceSelected)
end chooseAction

on reportError(messageText)
    try
        display dialog messageText buttons {"OK"} default button "OK" with title "Formularly"
    end try
    return "error=" & messageText
end reportError
'''

_CLIPBOARD_JS = r'''// Formularly clipboard helper for the macOS Office hooks.
// Runs under osascript -l JavaScript. Reads the custom pasteboard type
// org.formularly.equation written by the Formularly application and writes
// the payload (and the picture carriers when present) into the output folder.
// Prints a formularly-word/1 manifest for the calling AppleScript and VBA.

ObjC.import('AppKit');
ObjC.import('Foundation');

function manifestLine(key, value) {
  var text = String(value == null ? '' : value).replace(/[\r\n]+/g, ' ').trim();
  return key + '=' + text;
}

function manifestError(code, message) {
  return ['__PROTOCOL__', 'ok=0', manifestLine('code', code), manifestLine('error', message)].join('\n') + '\n';
}

function stringFromData(data) {
  if (!data || data.isNil()) return null;
  var text = $.NSString.alloc.initWithDataEncoding(data, $.NSUTF8StringEncoding);
  if (!text || text.isNil()) return null;
  try { return ObjC.unwrap(text); } catch (err) { return null; }
}

function writeString(path, text) {
  var value = $.NSString.alloc.initWithUTF8String(String(text));
  return !!value.writeToFileAtomicallyEncodingError(path, true, $.NSUTF8StringEncoding, null);
}

function writeData(path, data) {
  if (!data || data.isNil()) return false;
  return !!data.writeToFileAtomically(path, true);
}

function readPasteboard(outDir) {
  var pasteboard = $.NSPasteboard.generalPasteboard;
  var payloadData = pasteboard.dataForType('__PASTEBOARD__');
  if (!payloadData || payloadData.isNil()) {
    return manifestError('not_formularly', 'the pasteboard holds no Formularly equation');
  }
  var text = stringFromData(payloadData);
  var parsed = null;
  try { parsed = JSON.parse(text); } catch (err) { parsed = null; }
  if (!parsed || typeof parsed !== 'object' || typeof parsed.id !== 'string' || !parsed.id) {
    return manifestError('invalid_payload', 'the Formularly pasteboard data is not an equation payload');
  }
  if (!outDir) return manifestError('missing_folder', 'no folder was supplied for the clipboard payload');
  var payloadPath = outDir + '/payload.json';
  if (!writeString(payloadPath, text)) return manifestError('write_failed', 'cannot write the clipboard payload');
  var lines = ['__PROTOCOL__', 'ok=1'];
  lines.push(manifestLine('payload_json', payloadPath));
  lines.push(manifestLine('id', parsed.id));
  lines.push(manifestLine('kind', parsed.kind || 'inline'));
  lines.push(manifestLine('rev', parsed.rev || 1));
  var png = pasteboard.dataForType('__PNG__');
  if (png && !png.isNil()) {
    var pngPath = outDir + '/clipboard.png';
    if (writeData(pngPath, png)) lines.push(manifestLine('png', pngPath));
  }
  var svg = pasteboard.dataForType('__SVG__');
  if (svg && !svg.isNil()) {
    var svgPath = outDir + '/clipboard.svg';
    if (writeData(svgPath, svg)) lines.push(manifestLine('svg', svgPath));
  }
  return lines.join('\n') + '\n';
}

function run(argv) {
  var mode = argv[0] || 'read';
  if (mode === 'read') return readPasteboard(argv[1] || '');
  return manifestError('unknown_mode', 'unsupported clipboard helper mode');
}
'''

_README = '''# macOS Office hooks

This folder holds the generated files for Microsoft Word and PowerPoint on
macOS (Apple Silicon and Intel):

| File | Where it is installed | Purpose |
| --- | --- | --- |
| `FormularlyWord.applescript` | `~/Library/Application Scripts/com.microsoft.Word/` | `AppleScriptTask` handlers for the Word VBA template: `httpPostFile`, `temporaryFolder`, `openURL`, `editSession`, `readClipboard` |
| `FormularlyPowerPoint.applescript` | `~/Library/Application Scripts/com.microsoft.Powerpoint/` | the same handlers for the PowerPoint VBA add-in |
| `FormularlyClipboard.js` | both Application Scripts folders | reads `org.formularly.equation` and the picture types from the macOS pasteboard |
| `vba/` | imported into `Formularly.dotm` (Word Startup folder) | `Formularly.bas`, `FormularlyEvents.cls`, `FormularlyRibbon.xml` |
| `powerpoint-mac/` | imported into a `.ppam` add-in | `FormularlyPowerPoint.bas`, `FormularlyPowerPointEvents.cls`, `FormularlyPowerPointRibbon.xml` |

## How the pieces connect

1. Start the bundled Formularly application; it serves the local API on a
   loopback port.
2. Install the AppleScript and JavaScript files in the two Application Scripts
   folders listed above. `packaging/macos/install-office.sh` copies them from
   the application bundle when it is available.
3. Import the VBA files into a Word macro-enabled template (`.dotm`) placed in
   the Word Startup folder, and into a PowerPoint add-in (`.ppam`) loaded from
   **Tools > PowerPoint Add-ins**. The VBA modules install the Formularly tab
   and shortcuts.
4. Double-clicking a Formularly equation picture cancels the host's own
   double-click action, starts an editing session on the local service, opens
   the equation in Formularly, waits for **Update** or **Cancel**, and updates
   the picture, alternative text and `customXml` part in place when the
   equation was changed.
5. Copying in Formularly writes `org.formularly.equation`, a PNG and an SVG
   picture carrying the same record (plus HTML, RTF, plain text and LaTeX) to
   the macOS pasteboard. In Word, Command+V is routed to the template's paste
   handler, which inserts an editable equation; in PowerPoint use **Paste
   Formularly Equation** on the Formularly tab (PowerPoint has no macro
   keyboard binding API), while a plain paste still yields the picture.

## Limits that come from the hosts

* Word and PowerPoint for Mac do not host third-party OLE servers. The
  double-click handler lives in the VBA template/add-in, not in an OLE server.
* `AppleScriptTask` only loads scripts from `~/Library/Application Scripts/`
  for the host's bundle identifier (`com.microsoft.Word` and
  `com.microsoft.Powerpoint`).
* PowerPoint for Mac has no `Application.OnKey`/key-binding API, so Command+V
  cannot be replaced by a macro there; the ribbon command and the add-in pane
  cover that paste path.
* The scripts and the VBA projects have been checked statically and through
  the generated-source tests; they have not been executed in Word or
  PowerPoint for Mac.
'''


def _target_settings(target: str) -> Dict[str, str]:
    key = str(target or "word").strip().lower()
    if key not in PR.MAC_SCRIPT_FOLDERS:
        raise ValueError(f"unknown macOS Office target: {target!r}")
    folder = PR.MAC_SCRIPT_FOLDERS[key]
    return {
        "target": key,
        "target_name": "Word" if key == "word" else "PowerPoint",
        "bundle": folder["bundle"],
        "script": folder["script"],
        "clipboard": PR.CLIPBOARD_HELPER,
    }


def render_script(service_default: str = DEFAULT_SERVICE, target: str = "word") -> str:
    info = _target_settings(target)
    text = (
        _SCRIPT
        .replace("__TARGET_NAME__", info["target_name"])
        .replace("__TARGET__", info["target"])
        .replace("__BUNDLE__", info["bundle"])
        .replace("__CLIPBOARD__", info["clipboard"])
        .replace("__SCRIPT__", info["script"])
        .replace("__PASTEBOARD__", PR.PASTEBOARD_TYPE)
        .replace("__SERVICE__", service_default)
        .replace("__PROTOCOL__", PR.PROTOCOL)
        .replace("__EP_SESSION__", PR.OLE_SESSIONS_PATH)
        .replace("__EP_HANDOFF__", PR.HANDOFF_SESSION_PATH)
        .replace("__EP_STAGE__", PR.ENDPOINTS["stage"])
        .replace("__EP_HEALTH__", PR.ENDPOINTS["health"])
    )
    return text


def render_powerpoint_script(service_default: str = DEFAULT_SERVICE) -> str:
    return render_script(service_default, target="powerpoint")


def render_clipboard_helper() -> str:
    return (
        _CLIPBOARD_JS
        .replace("__PROTOCOL__", PR.PROTOCOL)
        .replace("__PASTEBOARD__", PR.PASTEBOARD_TYPE)
        .replace("__PNG__", PR.PASTEBOARD_PNG)
        .replace("__SVG__", PR.PASTEBOARD_SVG)
    )


def render_readme(service_default: str = DEFAULT_SERVICE) -> str:
    return _README.replace("DEFAULT_SERVICE", service_default)


def generate_mac(out_dir: Path | str, *, service_default: str = DEFAULT_SERVICE) -> Dict[str, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = {
        "FormularlyWord.applescript": render_script(service_default, target="word"),
        "FormularlyPowerPoint.applescript": render_powerpoint_script(service_default),
        PR.CLIPBOARD_HELPER: render_clipboard_helper(),
        "README.md": render_readme(service_default),
    }
    written: Dict[str, Path] = {}
    for name, text in files.items():
        target = out / name
        target.write_text(text, encoding="utf-8", newline="\n")
        written[name] = target
    return written


def _code_lines(text: str) -> List[str]:
    out: List[str] = []
    for line in text.replace("\r\n", "\n").split("\n"):
        # Remove a -- comment when it is outside a string literal.
        in_string = False
        i = 0
        cut = len(line)
        while i < len(line):
            ch = line[i]
            if ch == '"':
                in_string = not in_string
            elif ch == "-" and i + 1 < len(line) and line[i + 1] == "-" and not in_string:
                cut = i
                break
            i += 1
        out.append(line[:cut].strip())
    return out


def validate_applescript_source(text: str, target: str = "word") -> List[str]:
    errors: List[str] = []
    info = _target_settings(target)
    if any(ord(ch) > 127 and ch not in "«»" for ch in text):
        errors.append("AppleScript contains unexpected non-ASCII characters")
    if "\r\n" in text:
        errors.append("AppleScript must use LF line endings")
    lines = _code_lines(text)
    stack: List[tuple] = []
    handlers: List[str] = []
    handler_re = re.compile(r"^on\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(")
    bare_handler_re = re.compile(r"^on\s+(open\s+location|open|run)\b")
    for idx, line in enumerate(lines, 1):
        if not line:
            continue
        low = line.lower()
        m = handler_re.match(line)
        if m:
            stack.append(("on", m.group(1), idx))
            handlers.append(m.group(1))
            continue
        m = bare_handler_re.match(line)
        if m:
            name = m.group(1).replace(" ", "_")
            stack.append(("on", name, idx))
            handlers.append(name)
            continue
        if low == "end" or low.startswith("end "):
            if not stack:
                errors.append(f"line {idx}: unexpected end")
                continue
            kind, name, _ = stack.pop()
            if kind == "on":
                tail = low[3:].strip().replace(" ", "_")
                if tail and tail != name.lower():
                    errors.append(f"line {idx}: end {tail} does not close handler {name}")
            elif kind != low[3:].strip():
                errors.append(f"line {idx}: end {low[3:].strip()} closes {kind}")
            continue
        if re.match(r"^tell\b", low) and not re.search(r"\bto\b", low):
            stack.append(("tell", "", idx))
            continue
        if re.match(r"^if\b.*\bthen\s*$", low):
            stack.append(("if", "", idx))
            continue
        if re.match(r"^repeat\b", low):
            stack.append(("repeat", "", idx))
            continue
        if re.match(r"^try\b", low):
            stack.append(("try", "", idx))
            continue
    for kind, name, idx in stack:
        errors.append(f"line {idx}: unclosed {kind} {name}".strip())
    required_handlers = (
        "httpPostFile", "temporaryFolder", "openURL", "editSession", "readClipboard",
        "sessionError", "writeUTF8File", "manifestValue", "jsonStringValue",
        "handleURL", "stageFileAndTrigger", "pressShortcut", "chooseAction",
        "open", "open_location", "run",
    )
    for required in required_handlers:
        if required not in handlers:
            errors.append(f"missing AppleScript handler {required}")
    if "open location" not in text or "open theFiles" not in text:
        errors.append("AppleScript must handle URLs and dropped files")
    for forbidden in ("do Visual Basic", "run VB macro"):
        if forbidden.lower() in text.lower():
            errors.append(f"AppleScript must not rely on {forbidden!r}, which Word 2016+ for Mac removed")
    for token in (
        PR.PROTOCOL,
        PR.ENDPOINTS["stage"],
        PR.OLE_SESSIONS_PATH,
        PR.HANDOFF_SESSION_PATH,
        "format=manifest",
        "Authorization: Bearer",
        "com.microsoft.Word" if info["target"] == "word" else "com.microsoft.Powerpoint",
        info["script"],
        PR.CLIPBOARD_HELPER,
        "org.formularly.equation",
        "api/automation" if False else PR.ENDPOINTS["stage"],
        "System Events",
        "option down",
        "command down",
        "formularly://",
    ):
        if token not in text:
            errors.append(f"AppleScript is missing {token}")
    if "/usr/bin/osascript -l JavaScript" not in text:
        errors.append("AppleScript readClipboard must call the JXA helper")
    if text.count('"') % 2 != 0:
        errors.append("AppleScript has an odd number of double quotes")
    for open_ch, close_ch in (("(", ")"), ("{", "}")):
        if text.count(open_ch) != text.count(close_ch):
            errors.append(f"AppleScript has unbalanced {open_ch}{close_ch}")
    # Every shortcut key from the shared table must appear as a property.
    for key, shortcut in PR.SHORTCUTS.items():
        prop = "shortcut" + "".join(part.capitalize() for part in key.split("_"))
        if prop not in text:
            errors.append(f"AppleScript is missing shortcut property {prop}")
        if f'"{shortcut["key"]}"' not in text:
            errors.append(f"AppleScript is missing shortcut key {shortcut['key']!r} for {key}")
    return errors


def validate_clipboard_helper(text: str) -> List[str]:
    errors: List[str] = []
    if "\r\n" in text:
        errors.append("clipboard helper must use LF line endings")
    for token in (
        "ObjC.import('AppKit')",
        "ObjC.import('Foundation')",
        "NSPasteboard",
        PR.PASTEBOARD_TYPE,
        PR.PASTEBOARD_PNG,
        PR.PASTEBOARD_SVG,
        PR.PROTOCOL,
        "dataForType",
        "writeToFileAtomically",
        "function run(argv)",
    ):
        if token not in text:
            errors.append(f"clipboard helper is missing {token}")
    for open_ch, close_ch in (("{", "}"), ("(", ")"), ("[", "]")):
        if text.count(open_ch) != text.count(close_ch):
            errors.append(f"clipboard helper has unbalanced {open_ch}{close_ch}")
    if "do Visual Basic" in text or "run VB macro" in text:
        errors.append("clipboard helper must not rely on removed Word macro commands")
    return errors
