-- Formularly URL handler for script-based application wrappers.
-- Save as an application (Script Editor > File > Export > Application) and add
-- the formularly URL scheme and document type to its Info.plist.
on open location theURL
    set helperPath to "/Applications/Formularly.app/Contents/MacOS/formularly-open"
    if theURL starts with "formularly:" then
        do shell script quoted form of helperPath & " open " & quoted form of theURL
    end if
end open location

on open theFiles
    set helperPath to "/Applications/Formularly.app/Contents/MacOS/formularly-open"
    repeat with aFile in theFiles
        do shell script quoted form of helperPath & " open-file " & quoted form of (POSIX path of aFile)
    end repeat
end open
