"""PowerPoint VBA add-in generator for macOS and source checker.

PowerPoint for Mac has no third-party OLE server. The generated add-in
(``FormularlyPowerPoint.bas``, ``FormularlyPowerPointEvents.cls`` and
``FormularlyPowerPointRibbon.xml``) handles ``Application.WindowBeforeDoubleClick``
for Formularly equation pictures, starts an editing session on the local
Formularly service through ``AppleScriptTask`` and updates the picture, its
tagged identity, alternative text and presentation ``customXml`` part in place
when the editor reports Update.

The same sources compile as a ``.ppam`` add-in loaded from
**Tools > PowerPoint Add-ins**. They call the native automation and editing
session endpoints and the ``FormularlyPowerPoint.applescript`` hook.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List

from . import protocol as PR

DEFAULT_SERVICE = PR.SERVICE_DEFAULT
POWERPOINT_CALLBACKS = (
    "FormularlyInsertEquation",
    "FormularlyEditSelected",
    "FormularlyPasteEquation",
    "FormularlyOpenEditor",
)

_BAS = r'''Attribute VB_Name = "FormularlyPowerPoint"
Option Explicit

' Formularly equation add-in for Microsoft PowerPoint for Mac.
' Double-clicking a Formularly equation picture opens it in Formularly and
' updates the picture, alternative text and customXml part in place when the
' editor reports Update. Ribbon commands insert, edit and paste equations.

Public Const FORMULARLY_PROTOCOL As String = "__PROTOCOL__"
Public Const FORMULARLY_TAG_PREFIX As String = "eqe:v1:"
Public Const FORMULARLY_LEGACY_TAG_PREFIX As String = "meq:"
Public Const FORMULARLY_META_NS_PREFIX As String = "urn:eqe:equation:v1:"
Public Const FORMULARLY_LEGACY_STORE_NS As String = "urn:openmath:eq:1"
Public Const FORMULARLY_DEFAULT_SERVICE As String = "__SERVICE__"
Public Const FORMULARLY_VAR_SERVICE As String = "Formularly.ServiceUrl"
Public Const FORMULARLY_VAR_OPEN_MODE As String = "Formularly.OpenMode"
Public Const FORMULARLY_VAR_LAST_ID As String = "Formularly.LastEquationId"
Public Const FORMULARLY_PATH_PREPARE As String = "/api/automation/prepare"
Public Const FORMULARLY_PATH_RESOLVE As String = "/api/automation/resolve-selection"
Public Const FORMULARLY_PATH_STAGE As String = "/api/automation/stage"
Public Const FORMULARLY_PATH_TAKE As String = "/api/automation/take"
Public Const FORMULARLY_PATH_HEALTH As String = "/api/automation/health"
Public Const FORMULARLY_LINK_PREFIX As String = "formularly://equation/"
Public Const FORMULARLY_APPLE_SCRIPT As String = "FormularlyPowerPoint.applescript"
Public Const FORMULARLY_PASTEBOARD_TYPE As String = "__PASTEBOARD__"
Public Const FORMULARLY_TAG_ID As String = "FEQ_ID"
Public Const FORMULARLY_TAG_REV As String = "FEQ_REV"
Public Const FORMULARLY_TAG_KIND As String = "FEQ_KIND"
Public Const FORMULARLY_EDIT_TIMEOUT As Long = 900

Public gFormularlyEvents As FormularlyPowerPointEvents

Public Sub Auto_Open()
    FormularlyStartEvents
End Sub

Public Sub AutoExec()
    FormularlyStartEvents
End Sub

Public Sub FormularlyStartEvents()
    If gFormularlyEvents Is Nothing Then
        Set gFormularlyEvents = New FormularlyPowerPointEvents
        Set gFormularlyEvents.App = Application
    End If
End Sub

' ---------------------------------------------------------------------------
' Ribbon callbacks
' ---------------------------------------------------------------------------

Public Sub FormularlyInsertEquation(control As IRibbonControl)
    FormularlyInsertStagedEquation
End Sub

Public Sub FormularlyEditSelected(control As IRibbonControl)
    FormularlyEditSelectedShape
End Sub

Public Sub FormularlyPasteEquation(control As IRibbonControl)
    FormularlyPasteEquationMacro
End Sub

Public Sub FormularlyOpenEditor(control As IRibbonControl)
    FormularlyOpenPanel
End Sub

' ---------------------------------------------------------------------------
' Selection and identity
' ---------------------------------------------------------------------------

Public Function FormularlySelectedShapeFromSelection(ByVal sel As Selection) As Shape
    On Error Resume Next
    If sel.Type = ppSelectionShapes Then
        If sel.ShapeRange.Count >= 1 Then
            Set FormularlySelectedShapeFromSelection = sel.ShapeRange(1)
        End If
    End If
    On Error GoTo 0
End Function

Public Function FormularlySelectedShape() As Shape
    On Error Resume Next
    Set FormularlySelectedShape = FormularlySelectedShapeFromSelection(Application.ActiveWindow.Selection)
    On Error GoTo 0
End Function

Public Function FormularlyShapeTag(ByVal shp As Shape, ByVal name As String) As String
    On Error Resume Next
    FormularlyShapeTag = CStr(shp.Tags(name))
    On Error GoTo 0
End Function

Public Function FormularlyExtractTagId(ByVal text As String) As String
    Dim p As Long, rest As String, ch As String, out As String, i As Long
    p = InStr(1, text, FORMULARLY_TAG_PREFIX, vbTextCompare)
    If p > 0 Then
        rest = Mid$(text, p + Len(FORMULARLY_TAG_PREFIX))
    Else
        p = InStr(1, text, FORMULARLY_LEGACY_TAG_PREFIX, vbTextCompare)
        If p > 0 Then
            rest = Mid$(text, p + Len(FORMULARLY_LEGACY_TAG_PREFIX))
        Else
            p = InStr(1, text, FORMULARLY_LINK_PREFIX, vbTextCompare)
            If p > 0 Then
                rest = Mid$(text, p + Len(FORMULARLY_LINK_PREFIX))
            Else
                Exit Function
            End If
        End If
    End If
    For i = 1 To Len(rest)
        ch = Mid$(rest, i, 1)
        If (ch >= "0" And ch <= "9") Or (ch >= "a" And ch <= "z") Or (ch >= "A" And ch <= "Z") _
                Or ch = "-" Or ch = "_" Then
            out = out & ch
        Else
            Exit For
        End If
    Next i
    If Len(out) = 36 Or Len(out) = 15 Then FormularlyExtractTagId = out
End Function

Public Function FormularlyExtractTagRev(ByVal text As String) As Long
    Dim p As Long, i As Long, ch As String, digits As String
    p = InStr(1, text, "#r", vbTextCompare)
    If p = 0 Then Exit Function
    For i = p + 2 To Len(text)
        ch = Mid$(text, i, 1)
        If ch >= "0" And ch <= "9" Then
            digits = digits & ch
        Else
            Exit For
        End If
    Next i
    If Len(digits) > 0 Then FormularlyExtractTagRev = CLng(Val(digits))
End Function

Public Function FormularlyShapeEquationId(ByVal shp As Shape) As String
    Dim value As String
    If shp Is Nothing Then Exit Function
    value = FormularlyShapeTag(shp, FORMULARLY_TAG_ID)
    If Len(value) > 0 Then
        FormularlyShapeEquationId = value
        Exit Function
    End If
    value = FormularlyExtractTagId(shp.AlternativeText)
    If Len(value) = 0 Then value = FormularlyExtractTagId(shp.Name)
    FormularlyShapeEquationId = value
End Function

Public Function FormularlyShapeEquationRev(ByVal shp As Shape) As Long
    Dim value As String
    If shp Is Nothing Then Exit Function
    value = FormularlyShapeTag(shp, FORMULARLY_TAG_REV)
    If Len(value) > 0 Then
        FormularlyShapeEquationRev = CLng(Val(value))
        Exit Function
    End If
    FormularlyShapeEquationRev = FormularlyExtractTagRev(shp.AlternativeText)
End Function

Public Function FormularlySelectedEquationIdFromSelection(ByVal sel As Selection) As String
    Dim shp As Shape
    Set shp = FormularlySelectedShapeFromSelection(sel)
    If Not shp Is Nothing Then FormularlySelectedEquationIdFromSelection = FormularlyShapeEquationId(shp)
End Function

' ---------------------------------------------------------------------------
' Document variables, URLs and HTTP transport
' ---------------------------------------------------------------------------

Public Function FormularlyServiceUrl() As String
    Dim value As String
    value = Trim$(FormularlyGetVariable(FORMULARLY_VAR_SERVICE, FORMULARLY_DEFAULT_SERVICE))
    If Len(value) = 0 Then value = FORMULARLY_DEFAULT_SERVICE
    If Right$(value, 1) = "/" Then value = Left$(value, Len(value) - 1)
    FormularlyServiceUrl = value
End Function

Public Function FormularlyGetVariable(ByVal name As String, ByVal fallback As String) As String
    Dim v As Variable
    On Error Resume Next
    For Each v In ActivePresentation.Variables
        If v.Name = name Then
            FormularlyGetVariable = CStr(v.Value)
            Exit Function
        End If
    Next v
    On Error GoTo 0
    FormularlyGetVariable = fallback
End Function

Public Sub FormularlySetVariable(ByVal name As String, ByVal value As String)
    If Len(value) > 255 Then value = Left$(value, 255)
    On Error Resume Next
    ActivePresentation.Variables(name).Value = value
    If Err.Number <> 0 Then
        Err.Clear
        ActivePresentation.Variables.Add name, value
    End If
    On Error GoTo 0
End Sub

Public Function FormularlyOpenMode() As String
    Dim mode As String
    mode = LCase$(Trim$(FormularlyGetVariable(FORMULARLY_VAR_OPEN_MODE, "panel")))
    If mode <> "window" And mode <> "panel" Then mode = "panel"
    FormularlyOpenMode = mode
End Function

Public Function FormularlyEquationUrl(ByVal eqId As String, ByVal rev As Long, ByVal mode As String) As String
    Dim url As String
    url = FORMULARLY_LINK_PREFIX & eqId & "?mode=" & mode
    If rev > 0 Then url = FORMULARLY_LINK_PREFIX & eqId & "?rev=" & CStr(rev) & "&mode=" & mode
    FormularlyEquationUrl = url
End Function

Public Function FormularlyLaunchUrl(ByVal url As String) As Boolean
    On Error Resume Next
#If Mac Then
    AppleScriptTask FORMULARLY_APPLE_SCRIPT, "openURL", url
    FormularlyLaunchUrl = True
#Else
    Shell "rundll32 url.dll,FileProtocolHandler " & url, vbNormalFocus
    FormularlyLaunchUrl = (Err.Number = 0)
#End If
    On Error GoTo 0
End Function

Public Function FormularlyHttpPost(ByVal url As String, ByVal body As String) As String
    Dim bodyPath As String
    bodyPath = FormularlyTempPath("formularly-pp-request.json")
    FormularlyWriteTextFile bodyPath, body
    FormularlyHttpPost = FormularlyHttpPostFile(url, bodyPath)
End Function

Public Function FormularlyHttpPostFile(ByVal url As String, ByVal bodyPath As String) As String
#If Mac Then
    FormularlyHttpPostFile = AppleScriptTask(FORMULARLY_APPLE_SCRIPT, "httpPostFile", url & "|" & bodyPath)
#Else
    Dim http As Object
    On Error GoTo Failed
    Set http = CreateObject("WinHttp.WinHttpRequest.5.1")
    http.SetTimeouts 5000, 5000, 15000, 60000
    http.Open "POST", url, False
    http.SetRequestHeader "Content-Type", "application/json; charset=utf-8"
    http.Send FormularlyReadBytes(bodyPath)
    FormularlyHttpPostFile = http.ResponseText
    Exit Function
Failed:
    FormularlyHttpPostFile = ""
#End If
End Function

Public Function FormularlyTempPath(ByVal fileName As String) As String
    Dim folder As String
#If Mac Then
    folder = AppleScriptTask(FORMULARLY_APPLE_SCRIPT, "temporaryFolder", "")
    If Len(folder) = 0 Then folder = "/tmp"
    If Right$(folder, 1) <> "/" Then folder = folder & "/"
#Else
    folder = Environ$("TEMP")
    If Len(folder) = 0 Then folder = Environ$("TMP")
    If Right$(folder, 1) <> "\" Then folder = folder & "\"
#End If
    FormularlyTempPath = folder & fileName
End Function

' ---------------------------------------------------------------------------
' Presentation customXml parts
' ---------------------------------------------------------------------------

Public Function FormularlyGetCustomXmlFor(ByVal eqId As String) As String
    Dim ns As String, parts As CustomXMLParts
    ns = FORMULARLY_META_NS_PREFIX & eqId
    On Error Resume Next
    Set parts = ActivePresentation.CustomXMLParts.SelectByNamespace(ns)
    If Not parts Is Nothing Then
        If parts.Count > 0 Then
            FormularlyGetCustomXmlFor = parts(1).XML
            Exit Function
        End If
    End If
    Set parts = ActivePresentation.CustomXMLParts.SelectByNamespace(FORMULARLY_LEGACY_STORE_NS)
    If Not parts Is Nothing Then
        Dim i As Long
        For i = 1 To parts.Count
            If InStr(1, parts(i).XML, eqId, vbTextCompare) > 0 Then
                FormularlyGetCustomXmlFor = parts(i).XML
                Exit Function
            End If
        Next i
    End If
    On Error GoTo 0
End Function

Public Sub FormularlyDeleteMetadataParts(ByVal eqId As String)
    Dim ns As String, parts As CustomXMLParts, i As Long
    ns = FORMULARLY_META_NS_PREFIX & eqId
    On Error Resume Next
    Set parts = ActivePresentation.CustomXMLParts.SelectByNamespace(ns)
    If Not parts Is Nothing Then
        For i = parts.Count To 1 Step -1
            parts(i).Delete
        Next i
    End If
    On Error GoTo 0
End Sub

Public Sub FormularlyStoreMetadata(ByVal manifest As String)
    Dim eqId As String, metaPath As String
    eqId = FormularlyManifestValue(manifest, "id")
    If Len(eqId) = 0 Then Exit Sub
    FormularlySetVariable FORMULARLY_VAR_LAST_ID, eqId
    metaPath = FormularlyManifestValue(manifest, "meta_xml")
    If Len(metaPath) = 0 Then Exit Sub
    Dim xml As String
    xml = FormularlyReadTextFile(metaPath)
    If Len(xml) = 0 Then Exit Sub
    FormularlyDeleteMetadataParts eqId
    ActivePresentation.CustomXMLParts.Add xml
End Sub

' ---------------------------------------------------------------------------
' Resolve selected shape, start an editing session, update in place
' ---------------------------------------------------------------------------

Public Function FormularlyResolveSelected() As String
    Dim shp As Shape, eqId As String, altText As String, customPath As String
    Set shp = FormularlySelectedShape()
    If shp Is Nothing Then Exit Function
    eqId = FormularlyShapeEquationId(shp)
    altText = shp.AlternativeText
    If Len(eqId) > 0 Then
        Dim customXml As String
        customXml = FormularlyGetCustomXmlFor(eqId)
        If Len(customXml) > 0 Then
            customPath = FormularlyTempPath("formularly-pp-custom-" & eqId & ".xml")
            FormularlyWriteTextFile customPath, customXml
        End If
    End If
    Dim body As String
    body = "{""protocol"":""" & FORMULARLY_PROTOCOL & """,""action"":""resolve-selection""""" & _
        ",""alt_text"":""" & FormularlyJsonEscape(altText) & """,""eq_id"":""" & eqId & """" & _
        ",""custom_xml_path"":""" & FormularlyJsonEscape(customPath) & """}"
    FormularlyResolveSelected = FormularlyHttpPost(FormularlyServiceUrl() & FORMULARLY_PATH_RESOLVE, body)
End Function

Public Sub FormularlyEditSelectedShape()
    If Not FormularlyRequireEditing() Then Exit Sub
    Dim shp As Shape
    Set shp = FormularlySelectedShape()
    If shp Is Nothing Then
        FormularlyShowMessage "Select a Formularly equation first."
        Exit Sub
    End If
    FormularlyEditShape shp
End Sub

Public Sub FormularlyEditShape(ByVal shp As Shape)
    On Error GoTo Failed
    Dim resolved As String
    resolved = FormularlyResolveSelected()
    If Len(resolved) = 0 Then
        FormularlyShowMessage "Formularly is not reachable at " & FormularlyServiceUrl() & ". Start Formularly and try again."
        Exit Sub
    End If
    If Not FormularlyManifestOk(resolved) Then
        FormularlyShowMessage "Formularly could not read the selected equation: " & FormularlyManifestValue(resolved, "error")
        Exit Sub
    End If
    Dim eqId As String, payloadPath As String, rev As Long, mode As String
    eqId = FormularlyManifestValue(resolved, "id")
    payloadPath = FormularlyManifestValue(resolved, "payload_json")
    rev = CLng(Val(FormularlyManifestValue(resolved, "rev")))
    mode = FormularlyOpenMode()
    Dim resultManifest As String, param As String
#If Mac Then
    param = FormularlyServiceUrl() & "|" & payloadPath & "|" & eqId & "|" & CStr(rev) & "|" & mode & "|powerpoint|" & CStr(FORMULARLY_EDIT_TIMEOUT)
    resultManifest = AppleScriptTask(FORMULARLY_APPLE_SCRIPT, "editSession", param)
#Else
    FormularlyShowMessage "Double-click editing with a Formularly picture is available on macOS; on Windows double-click the embedded Formularly object."
    Exit Sub
#End If
    If Len(resultManifest) = 0 Then
        FormularlyShowMessage "Formularly did not return an editing result."
        Exit Sub
    End If
    If Not FormularlyManifestOk(resultManifest) Then
        FormularlyShowMessage "Formularly could not open the equation: " & FormularlyManifestValue(resultManifest, "error")
        Exit Sub
    End If
    Dim status As String
    status = LCase$(FormularlyManifestValue(resultManifest, "status"))
    If status = "cancelled" Or status = "unchanged" Then Exit Sub
    If status <> "saved" And status <> "updated" And status <> "ok" Then
        FormularlyShowMessage "Formularly reported: " & status
        Exit Sub
    End If
    Dim updatedPayload As String
    updatedPayload = FormularlyManifestValue(resultManifest, "payload_json")
    If Len(updatedPayload) = 0 Then
        FormularlyShowMessage "Formularly saved the equation without returning its payload."
        Exit Sub
    End If
    FormularlyUpdateShapeFromPayload shp, updatedPayload
    Exit Sub
Failed:
    FormularlyShowMessage "Formularly: " & Err.Description & " (" & CStr(Err.Number) & ")"
End Sub

Public Sub FormularlyUpdateShapeFromPayload(ByVal shp As Shape, ByVal payloadPath As String)
    Dim payloadJson As String
    payloadJson = FormularlyReadTextFile(payloadPath)
    If Len(payloadJson) = 0 Then
        FormularlyShowMessage "The edited equation payload is empty."
        Exit Sub
    End If
    Dim options As String
    options = """host"":""powerpoint"",""numbered"":false"
    Dim body As String
    body = "{""protocol"":""" & FORMULARLY_PROTOCOL & """,""action"":""insert-display""""" & _
        ",""payload"":" & payloadJson & ",""options"":{" & options & "},""include_flatopc"":false}"
    Dim prepared As String
    prepared = FormularlyHttpPost(FormularlyServiceUrl() & FORMULARLY_PATH_PREPARE, body)
    If Len(prepared) = 0 Then
        FormularlyShowMessage "Formularly is not reachable at " & FormularlyServiceUrl() & "."
        Exit Sub
    End If
    If Not FormularlyManifestOk(prepared) Then
        FormularlyShowMessage "Formularly could not prepare the updated equation: " & FormularlyManifestValue(prepared, "error")
        Exit Sub
    End If
    Dim oldLeft As Single, oldTop As Single, oldWidth As Single, oldHeight As Single
    Dim oldName As String, oldId As String, oldRev As String, oldKind As String, oldAlt As String
    oldLeft = shp.Left
    oldTop = shp.Top
    oldWidth = shp.Width
    oldHeight = shp.Height
    oldName = shp.Name
    oldId = FormularlyManifestValue(prepared, "id")
    oldRev = FormularlyManifestValue(prepared, "rev")
    oldKind = "display"
    oldAlt = FormularlyManifestValue(prepared, "alt_text")
    Dim pngPath As String, svgPath As String
    pngPath = FormularlyManifestValue(prepared, "png")
    svgPath = FormularlyManifestValue(prepared, "svg")
    If Len(pngPath) = 0 And Len(svgPath) = 0 Then
        FormularlyShowMessage "The service produced no picture file."
        Exit Sub
    End If
    If Len(pngPath) = 0 Then pngPath = svgPath
    Dim slide As Slide
    Set slide = shp.Parent
    Dim newShape As Shape
    Set newShape = slide.Shapes.AddPicture(FileName:=pngPath, LinkToFile:=msoFalse, SaveWithDocument:=msoTrue, _
        Left:=oldLeft, Top:=oldTop, Width:=oldWidth, Height:=oldHeight)
    newShape.LockAspectRatio = msoFalse
    If oldWidth > 0 Then newShape.Width = oldWidth
    If oldHeight > 0 Then newShape.Height = oldHeight
    If Len(oldName) > 0 Then newShape.Name = oldName
    newShape.AlternativeText = oldAlt
    FormularlyApplyShapeMetadata newShape, oldId, oldRev, oldKind, prepared
    shp.Delete
    FormularlyStoreMetadata prepared
    On Error Resume Next
    newShape.Select
    On Error GoTo 0
End Sub

Public Sub FormularlyApplyShapeMetadata(ByVal shp As Shape, ByVal eqId As String, ByVal rev As String, ByVal kind As String, ByVal manifest As String)
    On Error Resume Next
    shp.Tags.Add FORMULARLY_TAG_ID, eqId
    shp.Tags.Add FORMULARLY_TAG_REV, rev
    shp.Tags.Add FORMULARLY_TAG_KIND, kind
    If Len(FormularlyManifestValue(manifest, "alt_text")) > 0 Then
        shp.AlternativeText = FormularlyManifestValue(manifest, "alt_text")
    End If
    On Error GoTo 0
End Sub

' ---------------------------------------------------------------------------
' Insert from the staging queue and paste from the macOS pasteboard
' ---------------------------------------------------------------------------

Public Sub FormularlyInsertStagedEquation()
    If Not FormularlyRequireEditing() Then Exit Sub
    Dim body As String, taken As String
    body = "{""protocol"":""" & FORMULARLY_PROTOCOL & """,""action"":""take"",""host"":""powerpoint"",""slot"":""default""}"
    taken = FormularlyHttpPost(FormularlyServiceUrl() & FORMULARLY_PATH_TAKE, body)
    If Len(taken) = 0 Then
        FormularlyShowMessage "Formularly is not reachable at " & FormularlyServiceUrl() & "."
        Exit Sub
    End If
    If Not FormularlyManifestOk(taken) Then
        FormularlyShowMessage "No equation is waiting from Formularly: " & FormularlyManifestValue(taken, "error")
        Exit Sub
    End If
    Dim payloadPath As String
    payloadPath = FormularlyManifestValue(taken, "payload_json")
    If Len(payloadPath) = 0 Then
        FormularlyShowMessage "The staged equation has no payload."
        Exit Sub
    End If
    FormularlyInsertPictureFromPayload payloadPath
End Sub

Public Sub FormularlyPasteEquationMacro()
    If Not FormularlyRequireEditing() Then Exit Sub
#If Mac Then
    Dim manifest As String
    manifest = AppleScriptTask(FORMULARLY_APPLE_SCRIPT, "readClipboard", "")
#Else
    Dim manifest As String
    manifest = ""
#End If
    If Len(manifest) = 0 Then
        FormularlyShowMessage "The Formularly clipboard helper did not answer. Install FormularlyPowerPoint.applescript and FormularlyClipboard.js in ~/Library/Application Scripts/com.microsoft.Powerpoint/."
        Exit Sub
    End If
    If Not FormularlyManifestOk(manifest) Then
        Dim code As String
        code = FormularlyManifestValue(manifest, "code")
        If code = "not_formularly" Then
            FormularlyShowMessage "The clipboard does not hold a Formularly equation. Copy an equation in Formularly first."
        Else
            FormularlyShowMessage "Formularly could not read the clipboard: " & FormularlyManifestValue(manifest, "error")
        End If
        Exit Sub
    End If
    Dim payloadPath As String
    payloadPath = FormularlyManifestValue(manifest, "payload_json")
    If Len(payloadPath) = 0 Then
        FormularlyShowMessage "The clipboard payload is missing."
        Exit Sub
    End If
    FormularlyInsertPictureFromPayload payloadPath
End Sub

Public Sub FormularlyInsertPictureFromPayload(ByVal payloadPath As String)
    Dim payloadJson As String
    payloadJson = FormularlyReadTextFile(payloadPath)
    If Len(payloadJson) = 0 Then
        FormularlyShowMessage "The equation payload is empty."
        Exit Sub
    End If
    Dim body As String
    body = "{""protocol"":""" & FORMULARLY_PROTOCOL & """,""action"":""insert-display""""" & _
        ",""payload"":" & payloadJson & ",""options"":{""host"":""powerpoint"",""numbered"":false},""include_flatopc"":false}"
    Dim prepared As String
    prepared = FormularlyHttpPost(FormularlyServiceUrl() & FORMULARLY_PATH_PREPARE, body)
    If Len(prepared) = 0 Then
        FormularlyShowMessage "Formularly is not reachable at " & FormularlyServiceUrl() & "."
        Exit Sub
    End If
    If Not FormularlyManifestOk(prepared) Then
        FormularlyShowMessage "Formularly could not render the equation: " & FormularlyManifestValue(prepared, "error")
        Exit Sub
    End If
    Dim pngPath As String
    pngPath = FormularlyManifestValue(prepared, "png")
    If Len(pngPath) = 0 Then pngPath = FormularlyManifestValue(prepared, "svg")
    If Len(pngPath) = 0 Then
        FormularlyShowMessage "The service produced no picture file."
        Exit Sub
    End If
    Dim slide As Slide
    Set slide = ActiveWindow.View.Slide
    Dim slideWidth As Single, slideHeight As Single, widthPt As Single, heightPt As Single
    slideWidth = ActivePresentation.PageSetup.SlideWidth
    slideHeight = ActivePresentation.PageSetup.SlideHeight
    widthPt = CSng(FormularlyManifestValue(prepared, "width_pt"))
    heightPt = CSng(FormularlyManifestValue(prepared, "height_pt"))
    If widthPt <= 0 Then widthPt = slideWidth / 3#
    If heightPt <= 0 Then heightPt = slideHeight / 3#
    Dim shp As Shape
    Set shp = slide.Shapes.AddPicture(FileName:=pngPath, LinkToFile:=msoFalse, SaveWithDocument:=msoTrue, _
        Left:=(slideWidth - widthPt) / 2#, Top:=(slideHeight - heightPt) / 2#, Width:=widthPt, Height:=heightPt)
    shp.LockAspectRatio = msoFalse
    shp.AlternativeText = FormularlyManifestValue(prepared, "alt_text")
    FormularlyApplyShapeMetadata shp, FormularlyManifestValue(prepared, "id"), FormularlyManifestValue(prepared, "rev"), "display", prepared
    FormularlyStoreMetadata prepared
    On Error Resume Next
    shp.Select
    On Error GoTo 0
End Sub

Public Sub FormularlyOpenPanel()
    Dim eqId As String
    eqId = FormularlyGetVariable(FORMULARLY_VAR_LAST_ID, "")
    If Len(eqId) = 0 Then
        FormularlyShowMessage "No Formularly equation has been used in this presentation yet."
        Exit Sub
    End If
    FormularlyLaunchUrl FormularlyEquationUrl(eqId, 0, FormularlyOpenMode())
End Sub

Public Function FormularlyRequireEditing() As Boolean
    On Error Resume Next
    If ActivePresentation.ReadOnly Then
        FormularlyShowMessage "This presentation is read-only. Save an editable copy or click Enable Editing before changing an equation."
        Exit Function
    End If
    On Error GoTo 0
    FormularlyRequireEditing = True
End Function

' ---------------------------------------------------------------------------
' Manifest and UTF-8 file helpers
' ---------------------------------------------------------------------------

Public Function FormularlyManifestOk(ByVal manifest As String) As Boolean
    Dim text As String
    text = Replace(manifest, vbCrLf, vbLf)
    If Left$(text, Len(FORMULARLY_PROTOCOL) + 1) <> FORMULARLY_PROTOCOL & vbLf Then Exit Function
    FormularlyManifestOk = (FormularlyManifestValue(manifest, "ok") = "1")
End Function

Public Function FormularlyManifestValue(ByVal manifest As String, ByVal key As String) As String
    Dim text As String, lines() As String, i As Long, line As String, prefix As String
    text = Replace(Replace(manifest, vbCrLf, vbLf), vbCr, vbLf)
    lines = Split(text, vbLf)
    prefix = key & "="
    For i = LBound(lines) To UBound(lines)
        line = lines(i)
        If Len(line) >= Len(prefix) Then
            If Left$(line, Len(prefix)) = prefix Then
                FormularlyManifestValue = Mid$(line, Len(prefix) + 1)
                Exit Function
            End If
        End If
    Next i
End Function

Public Function FormularlyJsonEscape(ByVal text As String) As String
    Dim s As String
    s = Replace(text, "\", "\\")
    s = Replace(s, """", "\""")
    s = Replace(s, vbCrLf, "\n")
    s = Replace(s, vbCr, "\n")
    s = Replace(s, vbLf, "\n")
    s = Replace(s, vbTab, "\t")
    FormularlyJsonEscape = s
End Function

Public Function FormularlyReadBytes(ByVal path As String) As Byte()
    Dim data() As Byte
    If Len(path) = 0 Then
        FormularlyReadBytes = data
        Exit Function
    End If
    On Error GoTo Failed
    Dim fnum As Integer, size As Long
    fnum = FreeFile
    Open path For Binary Access Read As #fnum
    size = LOF(fnum)
    If size <= 0 Then
        Close #fnum
        FormularlyReadBytes = data
        Exit Function
    End If
    ReDim data(0 To size - 1)
    Get #fnum, 1, data
    Close #fnum
    FormularlyReadBytes = data
    Exit Function
Failed:
    On Error Resume Next
    Close #fnum
    FormularlyReadBytes = data
End Function

Public Function FormularlyReadTextFile(ByVal path As String) As String
    If Len(path) = 0 Then Exit Function
    Dim data() As Byte
    data = FormularlyReadBytes(path)
    On Error Resume Next
    If UBound(data) >= 0 Then FormularlyReadTextFile = FormularlyUtf8Decode(data)
    On Error GoTo 0
End Function

Public Sub FormularlyWriteTextFile(ByVal path As String, ByVal text As String)
    On Error GoTo Failed
    If Len(path) = 0 Then Exit Sub
    Dim data() As Byte
    data = FormularlyUtf8Encode(text)
    Dim fnum As Integer
    fnum = FreeFile
    Open path For Binary Access Write As #fnum
    If UBound(data) >= 0 Then Put #fnum, , data
    Close #fnum
    Exit Sub
Failed:
    On Error Resume Next
    Close #fnum
End Sub

Public Function FormularlyUtf8Encode(ByVal text As String) As Byte()
    Dim n As Long, i As Long, cp As Long, lo As Long
    Dim out() As Byte, pos As Long
    n = Len(text)
    ReDim out(0 To n * 4 + 3)
    If n <= 0 Then
        out(0) = 0
        FormularlyUtf8Encode = out
        Exit Function
    End If
    pos = 0
    i = 1
    Do While i <= n
        cp = AscW(Mid$(text, i, 1)) And &HFFFF&
        If cp >= &HD800& And cp <= &HDBFF& And i < n Then
            lo = AscW(Mid$(text, i + 1, 1)) And &HFFFF&
            If lo >= &HDC00& And lo <= &HDFFF& Then
                cp = &H10000 + (cp - &HD800&) * 1024 + (lo - &HDC00&)
                i = i + 1
            End If
        End If
        If cp < &H80& Then
            out(pos) = CByte(cp)
            pos = pos + 1
        ElseIf cp < &H800& Then
            out(pos) = CByte(&HC0& Or (cp \ &H40&))
            out(pos + 1) = CByte(&H80& Or (cp And &H3F&))
            pos = pos + 2
        ElseIf cp < &H10000 Then
            out(pos) = CByte(&HE0& Or (cp \ &H1000&))
            out(pos + 1) = CByte(&H80& Or ((cp \ &H40&) And &H3F&))
            out(pos + 2) = CByte(&H80& Or (cp And &H3F&))
            pos = pos + 3
        Else
            out(pos) = CByte(&HF0& Or (cp \ &H40000))
            out(pos + 1) = CByte(&H80& Or ((cp \ &H1000&) And &H3F&))
            out(pos + 2) = CByte(&H80& Or ((cp \ &H40&) And &H3F&))
            out(pos + 3) = CByte(&H80& Or (cp And &H3F&))
            pos = pos + 4
        End If
        i = i + 1
    Loop
    If pos > 0 Then ReDim Preserve out(0 To pos - 1)
    FormularlyUtf8Encode = out
End Function

Public Function FormularlyUtf8Decode(ByRef data() As Byte) As String
    Dim i As Long, n As Long, b As Long, cp As Long, b2 As Long, b3 As Long, b4 As Long
    Dim out As String, chunk As String, count As Long
    n = UBound(data) - LBound(data) + 1
    i = LBound(data)
    count = 0
    Do While i <= UBound(data)
        b = data(i) And &HFF&
        If b < &H80& Then
            cp = b
            i = i + 1
        ElseIf (b And &HE0&) = &HC0& And i + 1 <= UBound(data) Then
            b2 = data(i + 1) And &HFF&
            cp = ((b And &H1F&) * &H40&) Or (b2 And &H3F&)
            i = i + 2
        ElseIf (b And &HF0&) = &HE0& And i + 2 <= UBound(data) Then
            b2 = data(i + 1) And &HFF&
            b3 = data(i + 2) And &HFF&
            cp = ((b And &HF&) * &H1000&) Or ((b2 And &H3F&) * &H40&) Or (b3 And &H3F&)
            i = i + 3
        ElseIf (b And &HF8&) = &HF0& And i + 3 <= UBound(data) Then
            b2 = data(i + 1) And &HFF&
            b3 = data(i + 2) And &HFF&
            b4 = data(i + 3) And &HFF&
            cp = ((b And &H7&) * &H40000) Or ((b2 And &H3F&) * &H1000&) Or _
                ((b3 And &H3F&) * &H40&) Or (b4 And &H3F&)
            i = i + 4
        Else
            cp = &HFFFD&
            i = i + 1
        End If
        If cp < &H10000 Then
            chunk = chunk & ChrW$(cp And &HFFFF&)
        Else
            cp = cp - &H10000
            chunk = chunk & ChrW$(&HD800& + (cp \ 1024)) & ChrW$(&HDC00& + (cp Mod 1024))
        End If
        count = count + 1
        If count >= 512 Then
            out = out & chunk
            chunk = ""
            count = 0
        End If
    Loop
    FormularlyUtf8Decode = out & chunk
End Function

Public Sub FormularlyShowMessage(ByVal text As String)
    MsgBox text, vbInformation, "Formularly"
End Sub
'''

_CLS = r'''VERSION 1.0 CLASS
BEGIN
  MultiUse = -1  'True
END
Attribute VB_Name = "FormularlyPowerPointEvents"
Attribute VB_GlobalNameSpace = False
Attribute VB_Creatable = False
Attribute VB_PredeclaredId = False
Attribute VB_Exposed = False
Option Explicit

' Application events for the Formularly PowerPoint add-in.
' WindowBeforeDoubleClick cancels PowerPoint's own double-click action on a
' Formularly equation picture and opens the equation in an editing session.

Public WithEvents App As PowerPoint.Application

Private Sub App_WindowBeforeDoubleClick(ByVal Sel As Selection, Cancel As Boolean)
    Dim eqId As String
    eqId = FormularlySelectedEquationIdFromSelection(Sel)
    If Len(eqId) > 0 Then
        Cancel = True
        Dim shp As Shape
        Set shp = FormularlySelectedShapeFromSelection(Sel)
        If Not shp Is Nothing Then FormularlyEditShape shp
    End If
End Sub

Private Sub App_WindowSelectionChange(ByVal Sel As Selection)
    ' Selection changes need no action; double-clicks are handled above.
End Sub
'''

_RIBBON = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<customUI xmlns="http://schemas.microsoft.com/office/2009/07/customui">
  <ribbon>
    <tabs>
      <tab id="tabFormularlyPowerPoint" label="Formularly">
        <group id="grpFormularlyPowerPoint" label="Equations">
          <button id="btnPPInsert" label="Insert Equation" size="large" imageMso="EquationInsert" onAction="FormularlyInsertEquation" screentip="Insert the staged Formularly equation on a new picture on this slide" />
          <button id="btnPPEdit" label="Edit Selected" size="large" imageMso="EditDocument" onAction="FormularlyEditSelected" screentip="Open the selected Formularly equation in Formularly and update it in place" />
          <button id="btnPPPaste" label="Paste Equation" size="large" imageMso="Paste" onAction="FormularlyPasteEquation" screentip="Paste a Formularly equation copied from the Formularly editor" />
          <button id="btnPPOpen" label="Open Formularly" onAction="FormularlyOpenEditor" imageMso="TaskPane" />
        </group>
      </tab>
    </tabs>
  </ribbon>
</customUI>
'''


def render_bas(service_default: str = DEFAULT_SERVICE) -> str:
    return _BAS.replace("__SERVICE__", service_default).replace("__PROTOCOL__", PR.PROTOCOL).replace("__PASTEBOARD__", PR.PASTEBOARD_TYPE)


def render_events_cls() -> str:
    return _CLS


def render_ribbon_xml() -> str:
    return _RIBBON


def validate_powerpoint_vba_sources(files: Dict[str, str]) -> List[str]:
    errors: List[str] = []
    bas = files.get("FormularlyPowerPoint.bas", "")
    cls = files.get("FormularlyPowerPointEvents.cls", "")
    ribbon = files.get("FormularlyPowerPointRibbon.xml", "")
    for name, text in (("FormularlyPowerPoint.bas", bas), ("FormularlyPowerPointEvents.cls", cls)):
        if not text:
            errors.append(f"{name} is missing")
            continue
        if "\r\n" not in text:
            errors.append(f"{name} must use CRLF line endings")
        if "\n" in text.replace("\r\n", ""):
            errors.append(f"{name} contains a bare LF line ending")
        if not all(ord(ch) < 128 for ch in text):
            errors.append(f"{name} contains non-ASCII characters")
    if "Option Explicit" not in bas:
        errors.append("FormularlyPowerPoint.bas must contain Option Explicit")
    if "Option Explicit" not in cls:
        errors.append("FormularlyPowerPointEvents.cls must contain Option Explicit")
    for kind, opener in (("Sub", "Sub"), ("Function", "Function")):
        starts = len(re.findall(r"^\s*(?:Public|Private)?\s*" + opener + r"\s+", bas, re.MULTILINE))
        ends = len(re.findall(r"^\s*End " + opener + r"\s*$", bas, re.MULTILINE))
        if starts != ends:
            errors.append(f"FormularlyPowerPoint.bas has {starts} {kind} starts and {ends} End {kind} lines")
    if "WindowBeforeDoubleClick" not in cls:
        errors.append("FormularlyPowerPointEvents.cls must handle WindowBeforeDoubleClick")
    if "WithEvents App As PowerPoint.Application" not in cls:
        errors.append("FormularlyPowerPointEvents.cls must declare WithEvents App As PowerPoint.Application")
    if "FormularlyEditShape" not in cls:
        errors.append("FormularlyPowerPointEvents.cls must call FormularlyEditShape")
    for callback in POWERPOINT_CALLBACKS:
        if f"Public Sub {callback}(control As IRibbonControl)" not in bas:
            errors.append(f"callback {callback} is missing from FormularlyPowerPoint.bas")
        if f'onAction="{callback}"' not in ribbon:
            errors.append(f"ribbon has no onAction={callback}")
    for token in (
        PR.PROTOCOL,
        PR.ENDPOINTS["prepare"],
        PR.ENDPOINTS["resolve"],
        PR.ENDPOINTS["take"],
        PR.ENDPOINTS["stage"],
        "FormularlyPowerPoint.applescript",
        "AppleScriptTask",
        "editSession",
        "readClipboard",
        "formularly://equation/",
        PR.PASTEBOARD_TYPE,
    ):
        if token not in bas:
            errors.append(f"FormularlyPowerPoint.bas is missing {token}")
    if "formularly://edit?" in bas or "formularly://edit?" in cls:
        errors.append("PowerPoint sources must not use the retired formularly://edit link")
    if "OMaths" in bas or "OMaths" in cls:
        errors.append("PowerPoint sources must not create native equations")
    if "WindowBeforeDoubleClick" not in cls or "Cancel = True" not in cls:
        errors.append("double-click handler must cancel the host action")
    if bas.count('"') % 2 != 0:
        errors.append("FormularlyPowerPoint.bas has an odd number of double quotes")
    if cls.count('"') % 2 != 0:
        errors.append("FormularlyPowerPointEvents.cls has an odd number of double quotes")
    if "<customUI" not in ribbon or "tabFormularlyPowerPoint" not in ribbon:
        errors.append("FormularlyPowerPointRibbon.xml has no Formularly tab")
    return errors


def generate_powerpoint_vba(out_dir: Path | str, *, service_default: str = DEFAULT_SERVICE) -> Dict[str, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = {
        "FormularlyPowerPoint.bas": render_bas(service_default).replace("\n", "\r\n"),
        "FormularlyPowerPointEvents.cls": render_events_cls().replace("\n", "\r\n"),
        "FormularlyPowerPointRibbon.xml": render_ribbon_xml(),
    }
    written: Dict[str, Path] = {}
    for name, text in files.items():
        target = out / name
        target.write_bytes(text.encode("utf-8"))
        written[name] = target
    return written
