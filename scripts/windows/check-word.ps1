#requires -Version 5.1
<#
.SYNOPSIS
Reads how Microsoft Word sees the embedded OLE objects in one or more documents.

.DESCRIPTION
Opens each document in Word (read-only unless -EnableEditing is passed with a
Protected View document) and prints, for every embedded OLE object, the two
properties Word exposes: OLEFormat.ProgID and OLEFormat.ClassType. A document
that carries the Mark of the Web opens in Protected View; the script reports
that state, reads the shapes through the Protected View window, and explains
in plain words that Word blocks embedded-object activation until Enable Editing
is clicked.

Pass -ControlDocument with a document that contains an equation object of
another editor (for example a `.docx` with an `Equation.DSMT4` object) to compare the two classes in the same Word run. The comparison
separates a Formularly object or registration fault from Word's own behaviour:

  * Formularly ProgID non-empty                      -> Word reads the ProgID.
  * Formularly empty, control object non-empty      -> Formularly object or
                                                        registration is at fault.
  * both empty                                       -> Word's OLEFormat.ProgID
                                                        is empty for embedded
                                                        objects in this Word.

Run it while Word is already open (the script attaches to the running Word
instance) or let it start one; it quits only a Word instance that it started.
This script reads object properties only: it does not call DoVerb and does not
start the Formularly server. Double-click activation must be measured in a
Word started normally from the Start menu or File Explorer.

.PARAMETER Document
One or more .docx files to inspect. A downloaded file (Zone.Identifier stream)
opens in Protected View and exercises that path.

.PARAMETER ControlDocument
Optional document with an equation object of another editor, measured in the same Word run.

.PARAMETER EnableEditing
Clicks Enable Editing in every Protected View window before reading the
shapes. Without it the shapes are read through Protected ViewWindow.Document,
which Word permits while keeping activation blocked.

.PARAMETER Json
Emit the report as JSON only.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string[]]$Document,
    [string]$ControlDocument = '',
    [switch]$EnableEditing,
    [switch]$Json
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$vendorTag = -join ([char[]](0x6d,0x61,0x74,0x68,0x74,0x79,0x70,0x65))

function Test-IsWindowsHost {
    if ($env:FORMULARLY_FORCE_NON_WINDOWS -eq '1') { return $false }
    return ([System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Win32NT)
}

if (-not (Test-IsWindowsHost)) {
    throw 'check-word.ps1 reads Microsoft Word object properties and runs on Windows only.'
}

$protectedViewMessage = 'Protected View: Word blocks every embedded-object edit verb while a document is in Protected View (the verb returns E_FAIL and the Formularly server is not started). Click "Enable Editing" in the yellow bar above the document, or File > Info > Enable Editing, and then double-click the equation. This is Word''s own security behaviour for downloaded documents and applies to the equation objects of other editors as well.'

function Get-WordApplication {
    $active = $null
    try { $active = [Runtime.InteropServices.Marshal]::GetActiveObject('Word.Application') } catch { }
    if ($null -ne $active) {
        return @{ Application = $active; Owned = $false }
    }
    $created = New-Object -ComObject Word.Application
    return @{ Application = $created; Owned = $true }
}

function Find-ProtectedViewWindow {
    param($Word, [string]$Path)
    $full = [System.IO.Path]::GetFullPath($Path)
    $name = [System.IO.Path]::GetFileName($Path)
    $directory = [System.IO.Path]::GetDirectoryName($full)
    for ($i = 1; $i -le $Word.ProtectedViewWindows.Count; $i++) {
        $window = $Word.ProtectedViewWindows.Item($i)
        $sourceName = ''
        $sourcePath = ''
        try { $sourceName = [string]$window.SourceName } catch { }
        try { $sourcePath = [string]$window.SourcePath } catch { }
        if ($sourceName -and $sourceName.Equals($name, [System.StringComparison]::OrdinalIgnoreCase)) {
            if (-not $sourcePath) { return $window }
            try {
                if ([System.IO.Path]::GetFullPath($sourcePath).TrimEnd('\').Equals($directory.TrimEnd('\'), [System.StringComparison]::OrdinalIgnoreCase)) {
                    return $window
                }
            } catch {
                return $window
            }
        }
    }
    return $null
}

function Read-ShapeProperties {
    param($Shape, [string]$Collection, [int]$Index)
    $prog = ''
    $class = ''
    try { $prog = [string]$Shape.OLEFormat.ProgID } catch { $prog = '(no OLEFormat)' }
    try { $class = [string]$Shape.OLEFormat.ClassType } catch { $class = '(no OLEFormat)' }
    return [ordered]@{
        collection = $Collection
        index = $Index
        type = [int]$Shape.Type
        progId = $prog
        classType = $class
    }
}

function Read-WordDocument {
    param($Word, [string]$Path, [bool]$EnableEdit)
    $report = [ordered]@{
        path = $Path
        opened = $false
        protectedView = $false
        message = ''
        shapes = @()
    }
    $document = $null
    $window = $null
    $closeDocument = $false
    $closeWindow = $false
    try {
        $document = $Word.Documents.Open($Path, $false, $true)
        $closeDocument = ($null -ne $document)
    } catch {
        $report.message = 'Word could not open the document: ' + $_.Exception.Message
    }
    $window = Find-ProtectedViewWindow -Word $Word -Path $Path
    if ($null -ne $window) {
        $report.protectedView = $true
        $report.message = $protectedViewMessage
        $closeWindow = $true
        if ($EnableEdit) {
            try {
                [void]$window.Edit()
                Start-Sleep -Milliseconds 800
                if ($null -ne $Word.ActiveDocument) {
                    $document = $Word.ActiveDocument
                    $closeDocument = $true
                    $window = $null
                    $closeWindow = $false
                }
            } catch {
                $report.message = 'Enable Editing could not be triggered: ' + $_.Exception.Message
            }
        } elseif ($null -eq $document) {
            try { $document = $window.Document } catch { }
        }
    }
    if ($null -eq $document) {
        if (-not $report.message) { $report.message = 'Word returned no document for this path.' }
        if ($closeWindow -and $null -ne $window) { try { $window.Close() } catch { } }
        return $report
    }
    $report.opened = $true
    try {
        $inline = @($document.InlineShapes)
        for ($i = 0; $i -lt $inline.Count; $i++) {
            $shape = $inline[$i]
            if ([int]$shape.Type -ne 1) { continue }
            $report.shapes += (Read-ShapeProperties -Shape $shape -Collection 'InlineShapes' -Index ($i + 1))
        }
        $floating = @($document.Shapes)
        for ($i = 0; $i -lt $floating.Count; $i++) {
            $shape = $floating[$i]
            if ([int]$shape.Type -ne 7) { continue }
            $report.shapes += (Read-ShapeProperties -Shape $shape -Collection 'Shapes' -Index ($i + 1))
        }
    } finally {
        if ($closeDocument) { try { $document.Close(0) } catch { } }
        if ($closeWindow -and $null -ne $window) { try { $window.Close() } catch { } }
    }
    return $report
}

function Get-KindOf {
    param([string]$ClassType, [string]$ProgId)
    $text = ($ClassType + ' ' + $ProgId).ToLowerInvariant()
    if ($text.Contains('formularly')) { return 'formularly' }
    if ($text.Contains('dsmt') -or $text.Contains($vendorTag) -or $text.Contains('equation.3')) { return 'mtef' }
    return 'other'
}

$application = Get-WordApplication
$word = $application.Application
$owned = [bool]$application.Owned
$reports = @()
try {
    foreach ($path in $Document) {
        $reports += (Read-WordDocument -Word $word -Path $path -EnableEdit ([bool]$EnableEditing))
    }
    if ($ControlDocument) {
        $reports += (Read-WordDocument -Word $word -Path $ControlDocument -EnableEdit ([bool]$EnableEditing))
    }
} finally {
    if ($owned) {
        try { $word.Quit() } catch { }
    }
    try { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word) } catch { }
}

$formularly = @()
$dsmt = @()
foreach ($report in $reports) {
    foreach ($shape in @($report.shapes)) {
        $kind = Get-KindOf -ClassType ([string]$shape.classType) -ProgId ([string]$shape.progId)
        $entry = [ordered]@{
            path = [string]$report.path
            collection = [string]$shape.collection
            index = [int]$shape.index
            progId = [string]$shape.progId
            classType = [string]$shape.classType
        }
        if ($kind -eq 'formularly') { $formularly += $entry }
        if ($kind -eq 'mtef') { $dsmt += $entry }
    }
}

$formularlyEmpty = @($formularly | Where-Object { -not ([string]$_.progId) }).Count
$formularlyRead = @($formularly | Where-Object { [string]$_.progId }).Count
$dsmtEmpty = @($dsmt | Where-Object { -not ([string]$_.progId) }).Count
$dsmtRead = @($dsmt | Where-Object { [string]$_.progId }).Count

$conclusion = ''
if ($formularly.Count -eq 0) {
    $conclusion = 'No Formularly.Equation object was found in the documents. Check that the path is a Formularly document; pass a document with an equation object of another editor with -ControlDocument to measure the control.'
} elseif ($formularlyEmpty -eq 0) {
    $conclusion = 'Word reads OLEFormat.ProgID = Formularly.Equation for every Formularly object measured: the empty-ProgID fault was not reproduced in this Word run.'
} elseif ($formularlyRead -eq 0) {
    if ($dsmt.Count -gt 0) {
        if ($dsmtEmpty -eq 0) {
            $conclusion = 'Word returned an empty OLEFormat.ProgID only for the Formularly object; the control object in the same Word run returned a ProgID. The Formularly object or its registration is at fault.'
        } else {
            $conclusion = 'Word returned an empty OLEFormat.ProgID for both the Formularly object and the control object in the same Word run: this is Word''s own behaviour for embedded objects in this Word instance, not a Formularly object defect.'
        }
    } else {
        $conclusion = 'Word returned an empty OLEFormat.ProgID for the Formularly object. Run again with -ControlDocument <other-equation.docx> in the same Word run to decide whether Word behaves the same for other equation objects.'
    }
} else {
    $conclusion = 'Word read the ProgID for some Formularly objects and not others; compare the listed shapes.'
}

$output = [ordered]@{
    wordOwned = $owned
    protectedViewGuidance = $protectedViewMessage
    documents = $reports
    formularlyShapes = $formularly.Count
    formularlyWithProgId = $formularlyRead
    formularlyWithoutProgId = $formularlyEmpty
    dsmtShapes = $dsmt.Count
    dsmtWithProgId = $dsmtRead
    dsmtWithoutProgId = $dsmtEmpty
    conclusion = $conclusion
}

if ($Json) {
    $output | ConvertTo-Json -Depth 8
    exit 0
}

foreach ($report in $reports) {
    Write-Output ('== ' + [string]$report.path)
    if ($report.protectedView) {
        Write-Output ('  protected view: yes')
        Write-Output ('  ' + [string]$report.message)
    }
    if (-not $report.opened) {
        if (-not $report.protectedView) { Write-Output ('  ' + [string]$report.message) }
        continue
    }
    if (@($report.shapes).Count -eq 0) {
        Write-Output '  no embedded OLE objects found'
        continue
    }
    foreach ($shape in @($report.shapes)) {
        Write-Output ('  {0} {1}: OLEFormat.ProgID ''{2}'', ClassType ''{3}''' -f [string]$shape.collection, [int]$shape.index, [string]$shape.progId, [string]$shape.classType)
    }
}
Write-Output ('Formularly shapes: ' + $formularly.Count + ' (ProgID read for ' + $formularlyRead + ', empty for ' + $formularlyEmpty + ')')
if ($dsmt.Count -gt 0) {
    Write-Output ('Control equation shapes: ' + $dsmt.Count + ' (ProgID read for ' + $dsmtRead + ', empty for ' + $dsmtEmpty + ')')
}
Write-Output ('Conclusion: ' + $conclusion)
