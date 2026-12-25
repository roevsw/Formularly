-- Formularly hook for Microsoft PowerPoint on macOS.
-- Install into ~/Library/Application Scripts/com.microsoft.Powerpoint/ together with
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

property serviceURL : "http://127.0.0.1:8000"
property protocolVersion : "formularly-word/1"
property targetHost : "powerpoint"
property officeBundleID : "com.microsoft.Powerpoint"
property clipboardHelper : "FormularlyClipboard.js"
property scriptFileName : "FormularlyPowerPoint.applescript"
property pasteboardType : "org.formularly.equation"
property sessionEndpoint : "/api/ole/sessions"
property handoffEndpoint : "/api/handoff/session"
property stageEndpoint : "/api/automation/stage"
property healthEndpoint : "/api/automation/health"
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
