"""Word VBA template generator and source checker.

Emits three importable files for a Word macro-enabled template (``.dotm``):

``Formularly.bas``        standard module with the ribbon command bodies
``FormularlyEvents.cls``  class module wiring ``Application.WindowBeforeDoubleClick``
``FormularlyRibbon.xml``  Office 2010 custom UI ribbon definition

The VBA uses only the Word object model and a plain ``key=value`` manifest
returned by the local service, so the same source runs in Word for Windows and
Word for Mac.  On macOS the HTTP call and URL launch go through
``AppleScriptTask`` into ``FormularlyWord.applescript``.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from . import protocol as PR

DEFAULT_SERVICE = PR.SERVICE_DEFAULT

_BAS_TEMPLATE = r'''Attribute VB_Name = "Formularly"
Option Explicit

' Formularly Word integration for Formularly equation pictures.
' Ribbon commands insert, replace, read and convert equations through the
' local Formularly service. Works in Word for Windows and Word for Mac.

Public Const FORMULARLY_PROTOCOL As String = "__PROTOCOL__"
Public Const FORMULARLY_TAG_PREFIX As String = "eqe:v1:"
Public Const FORMULARLY_LEGACY_TAG_PREFIX As String = "meq:"
Public Const FORMULARLY_META_NS_PREFIX As String = "urn:eqe:equation:v1:"
Public Const FORMULARLY_LEGACY_STORE_NS As String = "urn:openmath:eq:1"
Public Const FORMULARLY_DEFAULT_SERVICE As String = "__SERVICE__"
Public Const FORMULARLY_VAR_SERVICE As String = "Formularly.ServiceUrl"
Public Const FORMULARLY_VAR_OPEN_MODE As String = "Formularly.OpenMode"
Public Const FORMULARLY_VAR_LAST_ID As String = "Formularly.LastEquationId"
Public Const FORMULARLY_VAR_FONT_SIZE As String = "Formularly.FontSize"
Public Const FORMULARLY_VAR_COLOR As String = "Formularly.Color"
Public Const FORMULARLY_PATH_PREPARE As String = "/api/automation/prepare"
Public Const FORMULARLY_PATH_RESOLVE As String = "/api/automation/resolve-selection"
Public Const FORMULARLY_PATH_TO_OMML As String = "/api/automation/to-omml"
Public Const FORMULARLY_PATH_STAGE As String = "/api/automation/stage"
Public Const FORMULARLY_PATH_TAKE As String = "/api/automation/take"
Public Const FORMULARLY_PATH_HEALTH As String = "/api/automation/health"
Public Const FORMULARLY_LINK_PREFIX As String = "formularly://equation/"
Public Const FORMULARLY_APPLE_SCRIPT As String = "FormularlyWord.applescript"
Public Const FORMULARLY_EDIT_TIMEOUT As Long = 900

Public gFormularlyEvents As FormularlyEvents

' ---------------------------------------------------------------------------
' Template startup
' ---------------------------------------------------------------------------

Public Sub AutoExec()
    FormularlyStartEvents
    FormularlyInstallShortcuts
End Sub

Public Sub AutoOpen()
    FormularlyStartEvents
    FormularlyInstallShortcuts
End Sub

Public Sub FormularlyStartEvents()
    If gFormularlyEvents Is Nothing Then
        Set gFormularlyEvents = New FormularlyEvents
        Set gFormularlyEvents.App = Application
    End If
End Sub

Public Sub FormularlyInstallShortcuts()
    On Error Resume Next
    With Application
        .CustomizationContext = ThisDocument
        .KeyBindings.Add KeyCode:=BuildKeyCode(wdKeyOption, wdKeyCommand, wdKeyI), _
            KeyCategory:=wdKeyCategoryMacro, Command:="FormularlyInsertInline"
        .KeyBindings.Add KeyCode:=BuildKeyCode(wdKeyOption, wdKeyCommand, wdKeyD), _
            KeyCategory:=wdKeyCategoryMacro, Command:="FormularlyInsertDisplay"
        .KeyBindings.Add KeyCode:=BuildKeyCode(wdKeyOption, wdKeyCommand, wdKeyN), _
            KeyCategory:=wdKeyCategoryMacro, Command:="FormularlyInsertNumbered"
        .KeyBindings.Add KeyCode:=BuildKeyCode(wdKeyOption, wdKeyCommand, wdKeyE), _
            KeyCategory:=wdKeyCategoryMacro, Command:="FormularlyEditSelected"
        .KeyBindings.Add KeyCode:=BuildKeyCode(wdKeyOption, wdKeyCommand, wdKeyR), _
            KeyCategory:=wdKeyCategoryMacro, Command:="FormularlyReplaceSelected"
#If Mac Then
        .KeyBindings.Add KeyCode:=BuildKeyCode(wdKeyCommand, wdKeyV), _
            KeyCategory:=wdKeyCategoryMacro, Command:="FormularlyPasteEquationMacro"
#End If
    End With
    On Error GoTo 0
End Sub

' ---------------------------------------------------------------------------
' Ribbon callbacks (names match FormularlyRibbon.xml onAction values)
' ---------------------------------------------------------------------------

Public Sub FormularlyInsertInline(control As IRibbonControl)
    FormularlyInsertStaged "insert-inline", False
End Sub

Public Sub FormularlyInsertDisplay(control As IRibbonControl)
    FormularlyInsertStaged "insert-display", False
End Sub

Public Sub FormularlyInsertNumbered(control As IRibbonControl)
    FormularlyInsertStaged "insert-numbered", True
End Sub

Public Sub FormularlyEditSelected(control As IRibbonControl)
    FormularlyOpenSelected
End Sub

Public Sub FormularlyReplaceSelected(control As IRibbonControl)
    FormularlyReplaceStaged
End Sub

Public Sub FormularlyPasteEquation(control As IRibbonControl)
    FormularlyPasteEquationMacro
End Sub

Public Sub FormularlyConvertToWordEquation(control As IRibbonControl)
    FormularlyConvertSelected
End Sub

Public Sub FormularlyFormatAll(control As IRibbonControl)
    FormularlyFormatDocument
End Sub

Public Sub FormularlyRenumber(control As IRibbonControl)
    FormularlyRenumberDocument
End Sub

Public Sub FormularlyOpenEditor(control As IRibbonControl)
    FormularlyOpenPanel
End Sub

' ---------------------------------------------------------------------------
' Protected View guard
' ---------------------------------------------------------------------------

Public Function FormularlyProtectedViewMessage() As String
    FormularlyProtectedViewMessage = "This document is open in Protected View. " & _
        "Click Enable Editing in the yellow bar above the document, then run the Formularly command again. " & _
        "Word blocks embedded-object editing while the document is in Protected View."
End Function

Public Function FormularlyRequireEditing() As Boolean
    Dim pv As Object
    On Error Resume Next
    Set pv = Application.ActiveProtectedViewWindow
    On Error GoTo 0
    If Not pv Is Nothing Then
        FormularlyShowMessage FormularlyProtectedViewMessage()
        Exit Function
    End If
    FormularlyRequireEditing = True
End Function

' ---------------------------------------------------------------------------
' Insert a staged equation (the automation service stages the payload for Word)
' ---------------------------------------------------------------------------

Public Sub FormularlyInsertStaged(ByVal action As String, ByVal numbered As Boolean)
    On Error GoTo Failed
    If Not FormularlyRequireEditing() Then Exit Sub
    Dim taken As String
    taken = FormularlyTakeStaged()
    If Len(taken) = 0 Then Exit Sub
    Dim payloadJson As String
    payloadJson = FormularlyReadTextFile(FormularlyManifestValue(taken, "payload_json"))
    If Len(payloadJson) = 0 Then
        FormularlyShowMessage "The staged equation file is empty. Send the equation from Formularly again."
        Exit Sub
    End If
    Dim prepared As String
    prepared = FormularlyRequestPrepare(payloadJson, action, numbered)
    If Len(prepared) = 0 Then Exit Sub
    If action = "insert-inline" Then
        FormularlyInsertInlineManifest prepared
    Else
        FormularlyInsertDisplayManifest prepared, (action = "insert-numbered")
    End If
    Exit Sub
Failed:
    FormularlyShowError
End Sub

Private Function FormularlyTakeStaged() As String
    Dim body As String
    body = "{""protocol"":""" & FORMULARLY_PROTOCOL & """,""action"":""take"",""host"":""word"",""slot"":""default""}"
    Dim manifest As String
    manifest = FormularlyHttpPost(FormularlyServiceUrl() & FORMULARLY_PATH_TAKE, body)
    If Len(manifest) = 0 Then
        FormularlyShowMessage "Formularly is not reachable at " & FormularlyServiceUrl() & ". Start the Formularly service and try again."
        Exit Function
    End If
    If Not FormularlyManifestOk(manifest) Then
        FormularlyShowMessage "No equation is waiting from Formularly. Stage an equation through the local automation service and try again."
        Exit Function
    End If
    FormularlyTakeStaged = manifest
End Function

Private Function FormularlyRequestPrepare(ByVal payloadJson As String, ByVal action As String, _
        ByVal numbered As Boolean) As String
    Dim numberedText As String
    If numbered Then numberedText = "true" Else numberedText = "false"
    Dim body As String
    body = "{""protocol"":""" & FORMULARLY_PROTOCOL & """,""action"":""" & action & _
        """,""payload"":" & payloadJson & _
        ",""options"":{""host"":""word"",""numbered"":" & numberedText & "},""include_flatopc"":false}"
    Dim manifest As String
    manifest = FormularlyHttpPost(FormularlyServiceUrl() & FORMULARLY_PATH_PREPARE, body)
    If Len(manifest) = 0 Then
        FormularlyShowMessage "Formularly is not reachable at " & FormularlyServiceUrl() & ". Start the Formularly service and try again."
        Exit Function
    End If
    If Not FormularlyManifestOk(manifest) Then
        FormularlyShowMessage "Formularly could not prepare the equation: " & FormularlyManifestValue(manifest, "error")
        Exit Function
    End If
    FormularlyRequestPrepare = manifest
End Function

Private Function FormularlyInsertInlineManifest(ByVal manifest As String) As InlineShape
    Dim shp As InlineShape
    Set shp = FormularlyInsertPictureAtSelection(manifest)
    FormularlyStoreMetadata manifest
    Set FormularlyInsertInlineManifest = shp
End Function

Private Function FormularlyInsertDisplayManifest(ByVal manifest As String, ByVal numbered As Boolean) As InlineShape
    Dim para As Paragraph
    Set para = Selection.Paragraphs(1)
    Dim plain As String
    plain = Replace(para.Range.Text, vbCr, "")
    plain = Replace(plain, Chr$(7), "")
    If Len(Trim$(plain)) > 0 Or para.Range.InlineShapes.Count > 0 Or para.Range.Shapes.Count > 0 Then
        Selection.Collapse wdCollapseEnd
        Selection.TypeParagraph
        Set para = Selection.Paragraphs(1)
    End If
    Selection.Collapse wdCollapseStart
    Dim shp As InlineShape
    If numbered Then
        FormularlyApplyDisplayTabs para
        Selection.TypeText vbTab
        Set shp = FormularlyInsertPictureAtSelection(manifest, False)
        Selection.TypeText vbTab & "("
        FormularlyInsertSeqField FormularlyManifestValue(manifest, "id")
        Selection.TypeText ")"
    Else
        para.Alignment = wdAlignParagraphCenter
        Set shp = FormularlyInsertPictureAtSelection(manifest, False)
    End If
    FormularlyStoreMetadata manifest
    Set FormularlyInsertDisplayManifest = shp
End Function

Private Sub FormularlyApplyDisplayTabs(ByVal para As Paragraph)
    Dim contentWidth As Single
    With ActiveDocument.PageSetup
        contentWidth = .PageWidth - .LeftMargin - .RightMargin
    End With
    para.TabStops.ClearAll
    para.TabStops.Add Position:=contentWidth / 2#, Alignment:=wdAlignTabCenter
    para.TabStops.Add Position:=contentWidth, Alignment:=wdAlignTabRight
End Sub

Private Sub FormularlyInsertSeqField(ByVal eqId As String)
    On Error Resume Next
    Dim fld As Field
    Set fld = ActiveDocument.Fields.Add(Range:=Selection.Range, Type:=wdFieldEmpty, _
        Text:=" SEQ Equation \* ARABIC ", PreserveFormatting:=True)
    If Not fld Is Nothing Then
        ActiveDocument.Bookmarks.Add Name:=FormularlyBookmarkName(eqId, True), Range:=fld.Result
    End If
    Selection.MoveRight Unit:=wdCharacter, Count:=1
End Sub

Public Function FormularlyBookmarkName(ByVal eqId As String, ByVal numbered As Boolean) As String
    Dim core As String, prefix As String, name As String
    prefix = "meq_eq_"
    If numbered Then prefix = "meqnum_"
    core = Replace(eqId, "eq_", "")
    core = Replace(core, "-", "")
    name = prefix & core
    If Len(name) > 40 Then name = Left$(name, 40)
    FormularlyBookmarkName = name
End Function

Private Function FormularlyInsertPictureAtSelection(ByVal manifest As String, _
        Optional ByVal applyBaseline As Boolean = True) As InlineShape
    Dim pngPath As String, svgPath As String
    pngPath = FormularlyManifestValue(manifest, "png")
    svgPath = FormularlyManifestValue(manifest, "svg")
    Dim shp As InlineShape
    If Len(svgPath) > 0 Then
        On Error Resume Next
        Set shp = Selection.InlineShapes.AddPicture(FileName:=svgPath, LinkToFile:=False, SaveWithDocument:=True)
        If Err.Number <> 0 Then
            Err.Clear
            Set shp = Nothing
        End If
        On Error GoTo 0
    End If
    If shp Is Nothing Then
        If Len(pngPath) = 0 Then Err.Raise vbObjectError + 1100, , "The service produced no picture file."
        Set shp = Selection.InlineShapes.AddPicture(FileName:=pngPath, LinkToFile:=False, SaveWithDocument:=True)
    End If
    FormularlyApplyPictureGeometry shp, manifest, applyBaseline
    Selection.Collapse wdCollapseEnd
    Set FormularlyInsertPictureAtSelection = shp
End Function

Private Sub FormularlyApplyPictureGeometry(ByVal shp As InlineShape, ByVal manifest As String, _
        ByVal applyBaseline As Boolean)
    shp.LockAspectRatio = msoFalse
    shp.Width = CSng(FormularlyManifestValue(manifest, "width_pt"))
    shp.Height = CSng(FormularlyManifestValue(manifest, "height_pt"))
    shp.AlternativeText = FormularlyManifestValue(manifest, "alt_text")
    On Error Resume Next
    shp.Title = "Formularly equation"
    On Error GoTo 0
    If applyBaseline Then
        Dim halfPoints As Long
        halfPoints = CLng(Val(FormularlyManifestValue(manifest, "position_half_points")))
        If halfPoints <> 0 Then shp.Range.Font.Position = CSng(halfPoints) / 2#
    End If
End Sub

Private Sub FormularlyStoreMetadata(ByVal manifest As String)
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
    ActiveDocument.CustomXMLParts.Add xml
End Sub

Private Sub FormularlyDeleteMetadataParts(ByVal eqId As String)
    Dim ns As String, parts As CustomXMLParts, i As Long
    ns = FORMULARLY_META_NS_PREFIX & eqId
    On Error Resume Next
    Set parts = ActiveDocument.CustomXMLParts.SelectByNamespace(ns)
    If Not parts Is Nothing Then
        For i = parts.Count To 1 Step -1
            parts(i).Delete
        Next i
    End If
    On Error GoTo 0
End Sub

' ---------------------------------------------------------------------------
' Replace the selected equation in place
' ---------------------------------------------------------------------------

Public Sub FormularlyReplaceStaged()
    On Error GoTo Failed
    If Not FormularlyRequireEditing() Then Exit Sub
    Dim taken As String
    taken = FormularlyTakeStaged()
    If Len(taken) = 0 Then Exit Sub
    Dim payloadJson As String
    payloadJson = FormularlyReadTextFile(FormularlyManifestValue(taken, "payload_json"))
    If Len(payloadJson) = 0 Then Exit Sub
    Dim inlineShape As InlineShape, floating As Shape
    Set inlineShape = FormularlySelectedInlineShape(Selection)
    Set floating = FormularlySelectedShape(Selection)
    If inlineShape Is Nothing And floating Is Nothing Then
        FormularlyShowMessage "Select a Formularly equation first."
        Exit Sub
    End If
    FormularlyReplaceSelectionWithPayload inlineShape, floating, payloadJson, ""
    Exit Sub
Failed:
    FormularlyShowError
End Sub

Private Sub FormularlyReplaceSelectionWithPayload(ByVal inlineShape As InlineShape, ByVal floating As Shape, _
        ByVal payloadJson As String, ByVal forcedAction As String)
    Dim action As String
    action = forcedAction
    If Len(action) = 0 Then
        If InStr(1, payloadJson, """display"":true", vbTextCompare) > 0 Then
            If Not inlineShape Is Nothing Then
                If inlineShape.Range.Paragraphs(1).Range.Fields.Count > 0 Then
                    action = "insert-numbered"
                Else
                    action = "insert-display"
                End If
            Else
                action = "insert-inline"
            End If
        Else
            action = "insert-inline"
        End If
    End If
    Dim prepared As String
    prepared = FormularlyRequestPrepare(payloadJson, action, action = "insert-numbered")
    If Len(prepared) = 0 Then Exit Sub
    FormularlyReplaceShapesWithManifest inlineShape, floating, prepared, action
End Sub

Private Sub FormularlyReplaceShapesWithManifest(ByVal inlineShape As InlineShape, ByVal floating As Shape, _
        ByVal prepared As String, ByVal action As String)
    If Not inlineShape Is Nothing Then
        Dim oldW As Single, oldH As Single
        oldW = inlineShape.Width
        oldH = inlineShape.Height
        inlineShape.Range.Select
        Selection.Collapse wdCollapseStart
        Dim newShape As InlineShape
        Set newShape = FormularlyInsertPictureAtSelection(prepared, action = "insert-inline")
        If oldW > 0 Then newShape.Width = oldW
        If oldH > 0 Then newShape.Height = oldH
        inlineShape.Delete
    Else
        Dim oldLeft As Single, oldTop As Single, oldWidth As Single, oldHeight As Single
        oldLeft = floating.Left
        oldTop = floating.Top
        oldWidth = floating.Width
        oldHeight = floating.Height
        Dim anchor As Range
        Set anchor = floating.Anchor
        Dim replacement As Shape
        Set replacement = FormularlyInsertFloatingPicture(prepared, anchor, oldLeft, oldTop, oldWidth, oldHeight)
        floating.Delete
    End If
    FormularlyStoreMetadata prepared
End Sub

' ---------------------------------------------------------------------------
' Edit a selected equation in an editing session and update it on return
' ---------------------------------------------------------------------------

Public Sub FormularlyDoubleClickSelection(ByVal sel As Selection)
    On Error GoTo Failed
    If Not FormularlyRequireEditing() Then Exit Sub
    Dim eqId As String
    eqId = FormularlySelectedEquationIdFromSelection(sel)
    If Len(eqId) = 0 Then Exit Sub
#If Mac Then
    FormularlyEditSelectionWithSession sel
#Else
    FormularlyOpenEditorForId eqId, FormularlySelectedEquationRevFromSelection(sel), FormularlyOpenMode()
#End If
    Exit Sub
Failed:
    FormularlyShowError
End Sub

Public Sub FormularlyEditSelectionWithSession(ByVal sel As Selection)
    On Error GoTo Failed
    If Not FormularlyRequireEditing() Then Exit Sub
    Dim inlineShape As InlineShape, floating As Shape
    Set inlineShape = FormularlySelectedInlineShape(sel)
    Set floating = FormularlySelectedShape(sel)
    If inlineShape Is Nothing And floating Is Nothing Then
        FormularlyShowMessage "Select a Formularly equation first."
        Exit Sub
    End If
    Dim resolved As String
    resolved = FormularlyResolveSelectionManifest(sel)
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
    param = FormularlyServiceUrl() & "|" & payloadPath & "|" & eqId & "|" & CStr(rev) & "|" & mode & "|word|" & CStr(FORMULARLY_EDIT_TIMEOUT)
    resultManifest = AppleScriptTask(FORMULARLY_APPLE_SCRIPT, "editSession", param)
#Else
    resultManifest = ""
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
    Dim payloadJson As String
    payloadJson = FormularlyReadTextFile(updatedPayload)
    If Len(payloadJson) = 0 Then Exit Sub
    Dim action As String
    If FormularlyManifestValue(resolved, "display") = "1" Or InStr(1, payloadJson, """display"":true", vbTextCompare) > 0 Then
        If Not inlineShape Is Nothing Then
            If inlineShape.Range.Paragraphs(1).Range.Fields.Count > 0 Then
                action = "insert-numbered"
            Else
                action = "insert-display"
            End If
        Else
            action = "insert-inline"
        End If
    Else
        action = "insert-inline"
    End If
    FormularlyReplaceSelectionWithPayload inlineShape, floating, payloadJson, action
    Exit Sub
Failed:
    FormularlyShowError
End Sub

' ---------------------------------------------------------------------------
' Paste a Formularly equation from the macOS pasteboard
' ---------------------------------------------------------------------------

Public Sub FormularlyPasteEquationMacro()
    On Error GoTo Failed
    If Not FormularlyRequireEditing() Then Exit Sub
    Dim manifest As String
#If Mac Then
    manifest = AppleScriptTask(FORMULARLY_APPLE_SCRIPT, "readClipboard", "")
#Else
    manifest = ""
#End If
    If Len(manifest) = 0 Then
        FormularlyShowMessage "The Formularly clipboard helper did not answer. Install FormularlyWord.applescript and FormularlyClipboard.js in ~/Library/Application Scripts/com.microsoft.Word/."
        Exit Sub
    End If
    If Not FormularlyManifestOk(manifest) Then
        If FormularlyManifestValue(manifest, "code") = "not_formularly" Then
            Selection.Paste
            Exit Sub
        End If
        FormularlyShowMessage "Formularly could not read the clipboard: " & FormularlyManifestValue(manifest, "error")
        Exit Sub
    End If
    Dim payloadPath As String
    payloadPath = FormularlyManifestValue(manifest, "payload_json")
    If Len(payloadPath) = 0 Then
        FormularlyShowMessage "The clipboard payload is missing."
        Exit Sub
    End If
    Dim payloadJson As String
    payloadJson = FormularlyReadTextFile(payloadPath)
    If Len(payloadJson) = 0 Then Exit Sub
    Dim action As String
    If FormularlyManifestValue(manifest, "kind") = "display" Then
        action = "insert-display"
    Else
        action = "insert-inline"
    End If
    Dim prepared As String
    prepared = FormularlyRequestPrepare(payloadJson, action, False)
    If Len(prepared) = 0 Then Exit Sub
    If action = "insert-inline" Then
        FormularlyInsertInlineManifest prepared
    Else
        FormularlyInsertDisplayManifest prepared, False
    End If
    Exit Sub
Failed:
    FormularlyShowError
End Sub

Private Function FormularlyInsertFloatingPicture(ByVal manifest As String, ByVal anchor As Range, _
        ByVal leftPos As Single, ByVal topPos As Single, ByVal widthPt As Single, ByVal heightPt As Single) As Shape
    Dim pngPath As String, svgPath As String
    pngPath = FormularlyManifestValue(manifest, "png")
    svgPath = FormularlyManifestValue(manifest, "svg")
    Dim shp As Shape
    If Len(svgPath) > 0 Then
        On Error Resume Next
        Set shp = ActiveDocument.Shapes.AddPicture(FileName:=svgPath, LinkToFile:=False, _
            SaveWithDocument:=True, Left:=leftPos, Top:=topPos, Width:=widthPt, Height:=heightPt, Anchor:=anchor)
        If Err.Number <> 0 Then
            Err.Clear
            Set shp = Nothing
        End If
        On Error GoTo 0
    End If
    If shp Is Nothing Then
        Set shp = ActiveDocument.Shapes.AddPicture(FileName:=pngPath, LinkToFile:=False, _
            SaveWithDocument:=True, Left:=leftPos, Top:=topPos, Width:=widthPt, Height:=heightPt, Anchor:=anchor)
    End If
    shp.LockAspectRatio = msoFalse
    If widthPt > 0 Then shp.Width = widthPt
    If heightPt > 0 Then shp.Height = heightPt
    shp.AlternativeText = FormularlyManifestValue(manifest, "alt_text")
    On Error Resume Next
    shp.Title = "Formularly equation"
    On Error GoTo 0
    Set FormularlyInsertFloatingPicture = shp
End Function

' ---------------------------------------------------------------------------
' Open the editor for the selected equation (double-click and ribbon)
' ---------------------------------------------------------------------------

Public Function FormularlySelectedEquationIdFromSelection(ByVal sel As Selection) As String
    Dim text As String
    Dim shp As InlineShape, floating As Shape
    Set shp = FormularlySelectedInlineShape(sel)
    If Not shp Is Nothing Then
        text = shp.AlternativeText
    Else
        Set floating = FormularlySelectedShape(sel)
        If Not floating Is Nothing Then text = floating.AlternativeText
    End If
    FormularlySelectedEquationIdFromSelection = FormularlyExtractTagId(text)
End Function

Public Function FormularlySelectedEquationRevFromSelection(ByVal sel As Selection) As Long
    Dim text As String
    Dim shp As InlineShape, floating As Shape
    Set shp = FormularlySelectedInlineShape(sel)
    If Not shp Is Nothing Then
        text = shp.AlternativeText
    Else
        Set floating = FormularlySelectedShape(sel)
        If Not floating Is Nothing Then text = floating.AlternativeText
    End If
    FormularlySelectedEquationRevFromSelection = FormularlyExtractTagRev(text)
End Function

Public Sub FormularlyOpenSelected()
    On Error GoTo Failed
    If Not FormularlyRequireEditing() Then Exit Sub
    Dim eqId As String, rev As Long
    eqId = FormularlySelectedEquationIdFromSelection(Selection)
    If Len(eqId) = 0 Then
        FormularlyShowMessage "Select a Formularly equation first."
        Exit Sub
    End If
    rev = FormularlySelectedEquationRevFromSelection(Selection)
#If Mac Then
    FormularlyEditSelectionWithSession Selection
#Else
    FormularlyOpenEditorForId eqId, rev, FormularlyOpenMode()
#End If
    Exit Sub
Failed:
    FormularlyShowError
End Sub

Public Sub FormularlyOpenPanel()
    On Error GoTo Failed
    Dim eqId As String
    eqId = FormularlyGetVariable(FORMULARLY_VAR_LAST_ID, "")
    If Len(eqId) = 0 Then
        FormularlyShowMessage "No Formularly equation has been used in this document yet."
        Exit Sub
    End If
    FormularlyLaunchUrl FormularlyEquationUrl(eqId, 0, FormularlyOpenMode())
    Exit Sub
Failed:
    FormularlyShowError
End Sub

Public Function FormularlyOpenMode() As String
    Dim mode As String
    mode = LCase$(Trim$(FormularlyGetVariable(FORMULARLY_VAR_OPEN_MODE, "panel")))
    If mode <> "window" And mode <> "panel" Then mode = "panel"
    FormularlyOpenMode = mode
End Function

Public Function FormularlyEquationUrl(ByVal eqId As String, ByVal rev As Long, ByVal mode As String) As String
    If rev > 0 Then
        FormularlyEquationUrl = FORMULARLY_LINK_PREFIX & eqId & "?rev=" & CStr(rev) & "&mode=" & mode
    Else
        FormularlyEquationUrl = FORMULARLY_LINK_PREFIX & eqId & "?mode=" & mode
    End If
End Function

Public Function FormularlyOpenEditorForId(ByVal eqId As String, ByVal rev As Long, ByVal mode As String) As Boolean
    Dim url As String
    url = FormularlyEquationUrl(eqId, rev, mode)
    FormularlyOpenEditorForId = FormularlyLaunchUrl(url)
End Function

Public Function FormularlyLaunchUrl(ByVal url As String) As Boolean
    On Error Resume Next
#If Mac Then
    AppleScriptTask FORMULARLY_APPLE_SCRIPT, "openURL", url
    FormularlyLaunchUrl = True
#Else
    ActiveDocument.FollowHyperlink Address:=url, NewWindow:=False, AddToRecentFiles:=False
    If Err.Number = 0 Then
        FormularlyLaunchUrl = True
    Else
        Err.Clear
        Shell "rundll32 url.dll,FileProtocolHandler " & url, vbNormalFocus
        FormularlyLaunchUrl = (Err.Number = 0)
    End If
#End If
    On Error GoTo 0
End Function

' ---------------------------------------------------------------------------
' Read the selected equation through the service
' ---------------------------------------------------------------------------

Public Function FormularlyResolveSelectionManifest(ByVal sel As Selection) As String
    Dim altText As String, openXml As String
    Dim shp As InlineShape, floating As Shape
    Set shp = FormularlySelectedInlineShape(sel)
    If shp Is Nothing Then Set floating = FormularlySelectedShape(sel)
    If Not shp Is Nothing Then
        altText = shp.AlternativeText
    ElseIf Not floating Is Nothing Then
        altText = floating.AlternativeText
    Else
        Exit Function
    End If
    On Error Resume Next
    If Not shp Is Nothing Then
        openXml = shp.Range.WordOpenXML
    Else
        openXml = floating.Anchor.WordOpenXML
    End If
    On Error GoTo 0
    FormularlyResolveSelectionManifest = FormularlyResolveShapeManifest(altText, openXml)
End Function

Public Function FormularlyResolveShapeManifest(ByVal altText As String, ByVal openXml As String) As String
    Dim eqId As String
    eqId = FormularlyExtractTagId(altText)
    Dim customPath As String, openXmlPath As String
    If Len(eqId) > 0 Then
        Dim customXml As String
        customXml = FormularlyGetCustomXmlFor(eqId)
        If Len(customXml) > 0 Then
            customPath = FormularlyTempPath("formularly-custom-" & eqId & ".xml")
            FormularlyWriteTextFile customPath, customXml
        End If
    End If
    If Len(openXml) > 0 Then
        openXmlPath = FormularlyTempPath("formularly-openxml-" & Format$(Timer, "0") & ".xml")
        FormularlyWriteTextFile openXmlPath, openXml
    End If
    Dim body As String
    body = "{""protocol"":""" & FORMULARLY_PROTOCOL & """,""action"":""resolve-selection""" & _
        ",""alt_text"":""" & FormularlyJsonEscape(altText) & """,""eq_id"":""" & eqId & """" & _
        ",""custom_xml_path"":""" & FormularlyJsonEscape(customPath) & """" & _
        ",""word_openxml_path"":""" & FormularlyJsonEscape(openXmlPath) & """}"
    FormularlyResolveShapeManifest = FormularlyHttpPost(FormularlyServiceUrl() & FORMULARLY_PATH_RESOLVE, body)
End Function

Public Function FormularlyGetCustomXmlFor(ByVal eqId As String) As String
    Dim ns As String, parts As CustomXMLParts
    ns = FORMULARLY_META_NS_PREFIX & eqId
    On Error Resume Next
    Set parts = ActiveDocument.CustomXMLParts.SelectByNamespace(ns)
    If Not parts Is Nothing Then
        If parts.Count > 0 Then
            FormularlyGetCustomXmlFor = parts(1).XML
            Exit Function
        End If
    End If
    ' Older builds keep every equation inside one urn:openmath:eq:1 store.
    Set parts = ActiveDocument.CustomXMLParts.SelectByNamespace(FORMULARLY_LEGACY_STORE_NS)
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

' ---------------------------------------------------------------------------
' Convert the selected picture to a plain Word equation (explicit action)
' ---------------------------------------------------------------------------

Public Sub FormularlyConvertSelected()
    On Error GoTo Failed
    If Not FormularlyRequireEditing() Then Exit Sub
    Dim shp As InlineShape
    Set shp = FormularlySelectedInlineShape(Selection)
    If shp Is Nothing Then
        FormularlyShowMessage "Select a Formularly equation first."
        Exit Sub
    End If
    Dim resolved As String
    resolved = FormularlyResolveSelectionManifest(Selection)
    If Len(resolved) = 0 Then
        FormularlyShowMessage "Formularly is not reachable at " & FormularlyServiceUrl() & ". Start the Formularly service and try again."
        Exit Sub
    End If
    If Not FormularlyManifestOk(resolved) Then
        FormularlyShowMessage "Formularly could not read the selected equation: " & FormularlyManifestValue(resolved, "error")
        Exit Sub
    End If
    Dim payloadJson As String
    payloadJson = FormularlyReadTextFile(FormularlyManifestValue(resolved, "payload_json"))
    Dim displayText As String
    If InStr(1, payloadJson, """display"":true", vbTextCompare) > 0 Then displayText = "true" Else displayText = "false"
    Dim body As String
    body = "{""protocol"":""" & FORMULARLY_PROTOCOL & """,""action"":""to-omml"",""payload"":" & _
        payloadJson & ",""display"":" & displayText & "}"
    Dim converted As String
    converted = FormularlyHttpPost(FormularlyServiceUrl() & FORMULARLY_PATH_TO_OMML, body)
    If Len(converted) = 0 Then
        FormularlyShowMessage "Formularly is not reachable at " & FormularlyServiceUrl() & "."
        Exit Sub
    End If
    If Not FormularlyManifestOk(converted) Then
        FormularlyShowMessage "Formularly could not convert the equation: " & FormularlyManifestValue(converted, "error")
        Exit Sub
    End If
    Dim ommlXml As String
    ommlXml = FormularlyReadTextFile(FormularlyManifestValue(converted, "omml"))
    If Len(ommlXml) = 0 Then
        FormularlyShowMessage "The conversion produced no equation XML."
        Exit Sub
    End If
    Dim eqId As String
    eqId = FormularlyManifestValue(resolved, "id")
    shp.Range.Select
    Selection.InsertXML ommlXml
    FormularlyDeleteMetadataParts eqId
    FormularlyShowMessage "Converted to a Word equation."
    Exit Sub
Failed:
    FormularlyShowError
End Sub

' ---------------------------------------------------------------------------
' Batch actions over every Formularly picture in the document
' ---------------------------------------------------------------------------

Public Sub FormularlyFormatDocument()
    On Error GoTo Failed
    If Not FormularlyRequireEditing() Then Exit Sub
    Dim sizeText As String, colorText As String
    sizeText = FormularlyGetVariable(FORMULARLY_VAR_FONT_SIZE, "")
    colorText = FormularlyGetVariable(FORMULARLY_VAR_COLOR, "")
    Dim count As Long
    count = 0
    Dim i As Long
    For i = ActiveDocument.InlineShapes.Count To 1 Step -1
        Dim shp As InlineShape
        Set shp = ActiveDocument.InlineShapes(i)
        If Len(FormularlyExtractTagId(shp.AlternativeText)) > 0 Then
            If FormularlyReformatInlineFromSelection(shp, sizeText, colorText) Then count = count + 1
        End If
    Next i
    For i = ActiveDocument.Shapes.Count To 1 Step -1
        Dim floating As Shape
        Set floating = ActiveDocument.Shapes(i)
        If Len(FormularlyExtractTagId(floating.AlternativeText)) > 0 Then
            If FormularlyReformatFloating(floating, sizeText, colorText) Then count = count + 1
        End If
    Next i
    FormularlyShowMessage "Formatted " & CStr(count) & " Formularly equation(s)."
    Exit Sub
Failed:
    FormularlyShowError
End Sub

Private Function FormularlyReformatInlineFromSelection(ByVal shp As InlineShape, ByVal sizeText As String, _
        ByVal colorText As String) As Boolean
    On Error GoTo Failed
    Dim openXml As String
    On Error Resume Next
    openXml = shp.Range.WordOpenXML
    On Error GoTo Failed
    Dim resolved As String
    resolved = FormularlyResolveShapeManifest(shp.AlternativeText, openXml)
    If Not FormularlyManifestOk(resolved) Then Exit Function
    Dim payloadJson As String
    payloadJson = FormularlyReadTextFile(FormularlyManifestValue(resolved, "payload_json"))
    Dim action As String
    If InStr(1, payloadJson, """display"":true", vbTextCompare) > 0 Then
        If shp.Range.Paragraphs(1).Range.Fields.Count > 0 Then
            action = "insert-numbered"
        Else
            action = "insert-display"
        End If
    Else
        action = "insert-inline"
    End If
    Dim prepared As String
    prepared = FormularlyRequestPrepareFormatted(payloadJson, action, action = "insert-numbered", sizeText, colorText)
    If Len(prepared) = 0 Then Exit Function
    Dim rng As Range
    Set rng = shp.Range
    rng.Select
    Selection.Collapse wdCollapseStart
    Dim newShape As InlineShape
    Set newShape = FormularlyInsertPictureAtSelection(prepared, action = "insert-inline")
    shp.Delete
    FormularlyStoreMetadata prepared
    FormularlyReformatInlineFromSelection = True
    Exit Function
Failed:
    FormularlyReformatInlineFromSelection = False
End Function

Private Function FormularlyReformatFloating(ByVal floating As Shape, ByVal sizeText As String, _
        ByVal colorText As String) As Boolean
    On Error GoTo Failed
    Dim anchor As Range
    Set anchor = floating.Anchor
    Dim openXml As String
    On Error Resume Next
    openXml = anchor.WordOpenXML
    On Error GoTo Failed
    Dim resolved As String
    resolved = FormularlyResolveShapeManifest(floating.AlternativeText, openXml)
    If Not FormularlyManifestOk(resolved) Then Exit Function
    Dim payloadJson As String
    payloadJson = FormularlyReadTextFile(FormularlyManifestValue(resolved, "payload_json"))
    Dim prepared As String
    prepared = FormularlyRequestPrepareFormatted(payloadJson, "insert-inline", False, sizeText, colorText)
    If Len(prepared) = 0 Then Exit Function
    Dim replacement As Shape
    Set replacement = FormularlyInsertFloatingPicture(prepared, anchor, floating.Left, floating.Top, _
        floating.Width, floating.Height)
    floating.Delete
    FormularlyStoreMetadata prepared
    FormularlyReformatFloating = True
    Exit Function
Failed:
    FormularlyReformatFloating = False
End Function

Private Function FormularlyRequestPrepareFormatted(ByVal payloadJson As String, ByVal action As String, _
        ByVal numbered As Boolean, ByVal sizeText As String, ByVal colorText As String) As String
    Dim numberedText As String
    If numbered Then numberedText = "true" Else numberedText = "false"
    Dim options As String
    options = """host"":""word"",""numbered"":" & numberedText
    If Len(sizeText) > 0 Then options = options & ",""font_size_pt"":" & sizeText
    If Len(colorText) > 0 Then options = options & ",""color"":""" & FormularlyJsonEscape(colorText) & """"
    Dim body As String
    body = "{""protocol"":""" & FORMULARLY_PROTOCOL & """,""action"":""" & action & _
        """,""payload"":" & payloadJson & ",""options"":{" & options & "},""include_flatopc"":false}"
    Dim manifest As String
    manifest = FormularlyHttpPost(FormularlyServiceUrl() & FORMULARLY_PATH_PREPARE, body)
    If Not FormularlyManifestOk(manifest) Then
        FormularlyShowMessage "Formularly could not format an equation: " & FormularlyManifestValue(manifest, "error")
        Exit Function
    End If
    FormularlyRequestPrepareFormatted = manifest
End Function

Public Sub FormularlyRenumberDocument()
    On Error GoTo Failed
    If Not FormularlyRequireEditing() Then Exit Sub
    Dim counter As Long
    counter = 0
    Dim para As Paragraph
    For Each para In ActiveDocument.Paragraphs
        If para.Range.Fields.Count > 0 Then
            Dim hasEquation As Boolean
            hasEquation = False
            Dim k As Long
            For k = 1 To para.Range.InlineShapes.Count
                If Len(FormularlyExtractTagId(para.Range.InlineShapes(k).AlternativeText)) > 0 Then
                    hasEquation = True
                    Exit For
                End If
            Next k
            If hasEquation Then
                counter = counter + 1
                Dim fld As Field
                For Each fld In para.Range.Fields
                    If InStr(1, fld.Code.Text, "SEQ Equation", vbTextCompare) > 0 Then
                        fld.Code.Text = " SEQ Equation \* ARABIC \r " & CStr(counter) & " "
                        fld.Update
                    End If
                Next fld
            End If
        End If
    Next para
    FormularlyShowMessage "Numbered " & CStr(counter) & " display equation(s)."
    Exit Sub
Failed:
    FormularlyShowError
End Sub

' ---------------------------------------------------------------------------
' Selection helpers and tag parsing
' ---------------------------------------------------------------------------

Private Function FormularlySelectedInlineShape(ByVal sel As Selection) As InlineShape
    On Error Resume Next
    If sel.InlineShapes.Count >= 1 Then Set FormularlySelectedInlineShape = sel.InlineShapes(1)
    On Error GoTo 0
End Function

Private Function FormularlySelectedShape(ByVal sel As Selection) As Shape
    On Error Resume Next
    If sel.Shapes.Count >= 1 Then Set FormularlySelectedShape = sel.Shapes(1)
    On Error GoTo 0
End Function

Public Function FormularlyExtractTagId(ByVal text As String) As String
    Dim p As Long, rest As String, ch As String, out As String, i As Long
    p = InStr(1, text, FORMULARLY_TAG_PREFIX, vbTextCompare)
    If p > 0 Then
        rest = Mid$(text, p + Len(FORMULARLY_TAG_PREFIX))
    Else
        p = InStr(1, text, FORMULARLY_LEGACY_TAG_PREFIX, vbTextCompare)
        If p = 0 Then Exit Function
        rest = Mid$(text, p + Len(FORMULARLY_LEGACY_TAG_PREFIX))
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

' ---------------------------------------------------------------------------
' Document variables, service URL and HTTP transport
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
    For Each v In ActiveDocument.Variables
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
    ActiveDocument.Variables(name).Value = value
    If Err.Number <> 0 Then
        Err.Clear
        ActiveDocument.Variables.Add name, value
    End If
    On Error GoTo 0
End Sub

Public Function FormularlyHttpPost(ByVal url As String, ByVal body As String) As String
    Dim bodyPath As String
    bodyPath = FormularlyTempPath("formularly-request.json")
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
    If Len(folder) = 0 Then folder = CurDir$
    If Right$(folder, 1) <> "\" Then folder = folder & "\"
#End If
    FormularlyTempPath = folder & fileName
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
    If Len(text) = 0 Then Exit Sub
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

Public Function FormularlyFileExists(ByVal path As String) As Boolean
    On Error Resume Next
    If Len(path) > 0 Then FormularlyFileExists = (Len(Dir$(path)) > 0)
    On Error GoTo 0
End Function

' ---------------------------------------------------------------------------
' Messages
' ---------------------------------------------------------------------------

Public Sub FormularlyShowMessage(ByVal text As String)
    MsgBox text, vbInformation, "Formularly"
End Sub

Private Sub FormularlyShowError()
    FormularlyShowMessage "Formularly: " & Err.Description & " (" & CStr(Err.Number) & ")"
End Sub
'''

_CLS_TEMPLATE = r'''VERSION 1.0 CLASS
BEGIN
  MultiUse = -1  'True
END
Attribute VB_Name = "FormularlyEvents"
Attribute VB_GlobalNameSpace = False
Attribute VB_Creatable = False
Attribute VB_PredeclaredId = False
Attribute VB_Exposed = False
Option Explicit

' Application events for the Formularly template.
' WindowBeforeDoubleClick cancels Word's own double-click action on a
' Formularly equation picture and opens the equation in Formularly instead.

Public WithEvents App As Word.Application

Private Sub App_WindowBeforeDoubleClick(ByVal Sel As Selection, Cancel As Boolean)
    Dim eqId As String
    eqId = FormularlySelectedEquationIdFromSelection(Sel)
    If Len(eqId) > 0 Then
        Cancel = True
        If Not FormularlyRequireEditing() Then Exit Sub
        FormularlyDoubleClickSelection Sel
    End If
End Sub

Private Sub App_WindowSelectionChange(ByVal Sel As Selection)
    ' Selection changes need no action; double-clicks are handled above.
End Sub
'''

_RIBBON_TEMPLATE = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<customUI xmlns="http://schemas.microsoft.com/office/2009/07/customui">
  <ribbon>
    <tabs>
      <tab id="tabFormularly" label="Formularly">
        <group id="grpFormularlyInsert" label="Equations">
          <button id="btnInsertInline" label="Insert Inline" size="large" imageMso="EquationInsert" onAction="FormularlyInsertInline" screentip="Insert the staged Formularly equation inline at the cursor" />
          <button id="btnInsertDisplay" label="Insert Display" size="large" imageMso="EquationInsert" onAction="FormularlyInsertDisplay" screentip="Insert the staged equation centred on its own line" />
          <button id="btnInsertNumbered" label="Insert Numbered" size="large" imageMso="Numbering" onAction="FormularlyInsertNumbered" screentip="Insert the staged equation centred with a right-aligned equation number" />
          <button id="btnEditSelected" label="Edit Selected" size="large" imageMso="EditDocument" onAction="FormularlyEditSelected" screentip="Open the selected Formularly equation in Formularly" />
          <button id="btnReplaceSelected" label="Replace Selected" size="large" imageMso="Refresh" onAction="FormularlyReplaceSelected" screentip="Replace the selected equation with the staged equation" />
          <button id="btnPasteEquation" label="Paste Equation" size="large" imageMso="Paste" onAction="FormularlyPasteEquation" screentip="Paste a Formularly equation copied from the Formularly editor" />
        </group>
        <group id="grpFormularlyDocument" label="Document">
          <button id="btnConvertToWord" label="Convert to Word Equation" onAction="FormularlyConvertToWordEquation" imageMso="EquationInsert" screentip="Replace the selected Formularly equation with a plain Word equation" />
          <button id="btnFormatAll" label="Format All Equations" onAction="FormularlyFormatAll" imageMso="FontDialog" />
          <button id="btnRenumber" label="Renumber Equations" onAction="FormularlyRenumber" imageMso="Numbering" />
          <button id="btnOpenEditor" label="Open Formularly" onAction="FormularlyOpenEditor" imageMso="TaskPane" />
        </group>
      </tab>
    </tabs>
  </ribbon>
</customUI>
'''

_README_TEMPLATE = '''# Word VBA template

Files in this folder belong to a macro-enabled Word template (`.dotm`):

- `Formularly.bas` — standard module with the ribbon commands, picture insertion,
  in-place replacement, selection reading, conversion and batch actions.
- `FormularlyEvents.cls` — class module that handles the application's
  `WindowBeforeDoubleClick` event and opens Formularly for Formularly pictures.
- `FormularlyRibbon.xml` — custom UI ribbon definition for the **Formularly** tab.

## Build the template

1. Open Word and create a new blank document.
2. Save it as **Word Macro-Enabled Template (*.dotm)** named `Formularly.dotm`.
3. Press `Alt+F11` to open the VBA editor.
4. In the project explorer, right-click the project and choose **Import File…**;
   import `FormularlyEvents.cls` and `Formularly.bas` (in that order).
5. Close the VBA editor and save the template.
6. Add the ribbon: close Word, open `Formularly.dotm` in a RibbonX editor (or
   insert an Office 2010 Custom UI part), and paste the content of
   `FormularlyRibbon.xml` as `customUI/customUI.xml`.
7. Copy `Formularly.dotm` into the Word Startup folder so it loads for every
   document. On Windows this is the folder shown under
   **File > Options > Advanced > General > File Locations > Startup**. On macOS
   it is `~/Library/Group Containers/UBF8T346G9.Office/User Content.localized/Startup.localized/Word/`.

## macOS helper

Copy `FormularlyWord.applescript` from `generated/mac/` into
`~/Library/Application Scripts/com.microsoft.Word/`. VBA calls its
`httpPostFile`, `temporaryFolder` and `openURL` handlers through
`AppleScriptTask`. Grant Word Automation/Accessibility permission when macOS
asks, because the URL handler uses System Events to invoke the template
shortcut.

## Service address

The module posts to `__SERVICE__`. To use a different address per document, add
a document variable named `Formularly.ServiceUrl` containing the base URL.
`Formularly.OpenMode` accepts `panel` (default) or `window`.

These files drive the local automation service in
`equation_editor/formularly_word` (`python -m equation_editor.formularly_word
serve --port 8000` from a checkout). The installed Formularly application uses
its own OLE object and Office.js add-in paths instead; this template is the
optional picture-carrier automation route and was not executed in real Word.
When the service is not running the template shows a plain message with the
service address and changes nothing in the document.

## Protected View

Word opens documents downloaded from the internet in Protected View and blocks
embedded-object editing. Every command checks for `ActiveProtectedViewWindow`
first and tells the user to click **Enable Editing** in the yellow bar above the
document before running the command again (or before double-clicking an
equation). The same rule applies to the equation objects of other editors; it is Word's own
protection, not a fault in the object.

## Commands and shortcuts

| Command | Shortcut |
|---|---|
| Insert Inline | Option+Command+I |
| Insert Display | Option+Command+D |
| Insert Numbered | Option+Command+N |
| Edit Selected | Option+Command+E |
| Replace Selected | Option+Command+R |

Insert commands take the equation staged through `POST /api/automation/stage`
(a JSON request with the equation payload), and **Replace Selected** swaps the
selected picture in place. The template does not need a VSTO runtime and uses
the same source in Word for Windows and Word for Mac.
'''


def render_bas(service_default: str = DEFAULT_SERVICE) -> str:
    return (
        _BAS_TEMPLATE
        .replace("__PROTOCOL__", PR.PROTOCOL)
        .replace("__SERVICE__", service_default)
    )


def render_events_cls() -> str:
    return _CLS_TEMPLATE


def render_ribbon_xml() -> str:
    return _RIBBON_TEMPLATE


def render_readme(service_default: str = DEFAULT_SERVICE) -> str:
    return _README_TEMPLATE.replace("__SERVICE__", service_default)


def generate_vba(out_dir: Path | str, *, service_default: str = DEFAULT_SERVICE) -> Dict[str, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = {
        "Formularly.bas": render_bas(service_default),
        "FormularlyEvents.cls": render_events_cls(),
        "FormularlyRibbon.xml": render_ribbon_xml(),
        "README.md": render_readme(service_default),
    }
    written: Dict[str, Path] = {}
    for name, text in files.items():
        target = out / name
        newline = "\r\n" if name.endswith((".bas", ".cls")) else "\n"
        target.write_bytes(text.replace("\r\n", "\n").replace("\n", newline).encode("ascii" if name.endswith((".bas", ".cls")) else "utf-8"))
        written[name] = target
    return written


# ---------------------------------------------------------------------------
# Source checker
# ---------------------------------------------------------------------------

def _strip_vba_line(line: str) -> str:
    """Remove a trailing VBA comment while respecting doubled-quote strings."""
    in_string = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == '"':
            if in_string and i + 1 < len(line) and line[i + 1] == '"':
                i += 2
                continue
            in_string = not in_string
        elif ch == "'" and not in_string:
            return line[:i]
        i += 1
    return line


def _logical_lines(text: str) -> List[str]:
    raw = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    logical: List[str] = []
    buffer = ""
    for line in raw:
        if line.lstrip().startswith("Attribute ") or line.startswith("VERSION ") or line.strip() == "BEGIN" or line.strip() == "END" or line.strip().startswith("MultiUse"):
            continue
        stripped = _strip_vba_line(line).rstrip()
        if stripped.endswith(" _"):
            buffer += stripped[:-1].rstrip() + " "
            continue
        logical.append((buffer + stripped).strip())
        buffer = ""
    if buffer.strip():
        logical.append(buffer.strip())
    return logical


def _procedure_defs(lines: List[str]) -> Dict[str, str]:
    defs: Dict[str, str] = {}
    pat = re.compile(
        r"^(?:Public\s+|Private\s+|Friend\s+)?(?:Static\s+)?(Sub|Function|Property\s+(?:Get|Let|Set))\s+([A-Za-z_][A-Za-z0-9_]*)\s*\((.*)\)\s*(?:As\s+[A-Za-z_][A-Za-z0-9_.]*)?\s*$",
        re.IGNORECASE,
    )
    for line in lines:
        m = pat.match(line)
        if m:
            defs[m.group(2)] = line
    return defs


def validate_vba_sources(files: Dict[str, str]) -> List[str]:
    """Check the VBA modules and ribbon XML; return a list of problems."""
    errors: List[str] = []
    bas = files.get("Formularly.bas")
    cls = files.get("FormularlyEvents.cls")
    ribbon = files.get("FormularlyRibbon.xml")
    if bas is None:
        errors.append("Formularly.bas is missing")
        bas = ""
    if cls is None:
        errors.append("FormularlyEvents.cls is missing")
        cls = ""
    for name, text in (("Formularly.bas", bas), ("FormularlyEvents.cls", cls)):
        if not text:
            continue
        if any(ord(ch) > 127 for ch in text):
            errors.append(f"{name} contains non-ASCII characters")
        if "\r\n" not in text:
            errors.append(f"{name} must use CRLF line endings")
        if text.count('"') % 2 != 0:
            errors.append(f"{name} has an odd number of double quotes")
        body = _logical_lines(text)
        if not any(line.strip() == "Option Explicit" for line in body):
            errors.append(f"{name} is missing Option Explicit")
        for idx, line in enumerate(text.split("\n"), 1):
            if len(line.rstrip("\r")) > 240:
                errors.append(f"{name}:{idx} exceeds 240 characters")
        stack: List[Tuple[str, str, int]] = []
        for idx, line in enumerate(body, 1):
            low = line.lower()
            if not low:
                continue
            if re.match(r"^#if\b.*\bthen\b", low):
                stack.append(("#If", line, idx))
                continue
            if low.startswith("#end if"):
                if not stack or stack[-1][0] != "#If":
                    errors.append(f"{name}:{idx} unmatched #End If")
                else:
                    stack.pop()
                continue
            m = re.match(r"^(?:public\s+|private\s+|friend\s+)?(?:static\s+)?sub\s+([A-Za-z_][A-Za-z0-9_]*)", low)
            if m:
                stack.append(("Sub", m.group(1), idx))
                continue
            m = re.match(r"^(?:public\s+|private\s+|friend\s+)?(?:static\s+)?function\s+([A-Za-z_][A-Za-z0-9_]*)", low)
            if m:
                stack.append(("Function", m.group(1), idx))
                continue
            if re.match(r"^end sub\b", low):
                if not stack or stack[-1][0] != "Sub":
                    errors.append(f"{name}:{idx} End Sub without matching Sub")
                else:
                    stack.pop()
                continue
            if re.match(r"^end function\b", low):
                if not stack or stack[-1][0] != "Function":
                    errors.append(f"{name}:{idx} End Function without matching Function")
                else:
                    stack.pop()
                continue
            if re.match(r"^if\b.*\bthen\s*$", low):
                stack.append(("If", line, idx))
                continue
            if re.match(r"^elseif\b.*\bthen\s*$", low) or low == "else":
                continue
            if re.match(r"^end if\b", low):
                if not stack or stack[-1][0] != "If":
                    errors.append(f"{name}:{idx} End If without matching If")
                else:
                    stack.pop()
                continue
            if re.match(r"^for\b", low):
                if re.search(r"\bnext\b", low) is None:
                    stack.append(("For", line, idx))
                continue
            if re.match(r"^next\b", low):
                if not stack or stack[-1][0] != "For":
                    errors.append(f"{name}:{idx} Next without matching For")
                else:
                    stack.pop()
                continue
            if re.match(r"^with\b", low):
                stack.append(("With", line, idx))
                continue
            if re.match(r"^end with\b", low):
                if not stack or stack[-1][0] != "With":
                    errors.append(f"{name}:{idx} End With without matching With")
                else:
                    stack.pop()
                continue
            if re.match(r"^select\s+case\b", low):
                stack.append(("Select", line, idx))
                continue
            if re.match(r"^end select\b", low):
                if not stack or stack[-1][0] != "Select":
                    errors.append(f"{name}:{idx} End Select without matching Select Case")
                else:
                    stack.pop()
                continue
            if re.match(r"^do\b", low):
                stack.append(("Do", line, idx))
                continue
            if re.match(r"^loop\b", low):
                if not stack or stack[-1][0] != "Do":
                    errors.append(f"{name}:{idx} Loop without matching Do")
                else:
                    stack.pop()
                continue
        for kind, line, idx in stack:
            errors.append(f"{name}:{idx} unclosed {kind} block: {line[:60]}")
    all_lines = _logical_lines(bas) + _logical_lines(cls)
    defs = _procedure_defs(all_lines)
    # Every Formularly procedure invoked must exist in the project.
    for line in all_lines:
        code = line
        # Drop the text of string literals so file names do not look like calls.
        code = re.sub(r'"(?:[^"]|"")*"', '""', code)
        for name in re.findall(r"\b(Formularly[A-Za-z0-9_]+)\s*(?:\(|\s|$)", code):
            if name in defs or name in ("FormularlyEvents",):
                continue
            if name.startswith("Formularly") and name[10:11].isupper():
                errors.append(f"call to undefined procedure {name}")
    callbacks = [cb for cb in PR.VBA_CALLBACKS if cb not in defs]
    for cb in callbacks:
        errors.append(f"missing ribbon callback procedure {cb}")
    for cb in PR.VBA_CALLBACKS:
        signature = defs.get(cb, "")
        if cb in defs and "control As IRibbonControl" not in signature:
            errors.append(f"ribbon callback {cb} must accept control As IRibbonControl")
    if "WindowBeforeDoubleClick" not in cls or "WithEvents App As Word.Application" not in cls:
        errors.append("FormularlyEvents.cls must handle WindowBeforeDoubleClick through WithEvents App")
    if "AppleScriptTask" not in bas:
        errors.append("Formularly.bas must use AppleScriptTask on macOS")
    for token in ("formularly://equation/", "editSession", "readClipboard", "FormularlyDoubleClickSelection",
                  "FormularlyEditSelectionWithSession", "FormularlyPasteEquationMacro",
                  "FormularlyEquationUrl", "wdKeyV"):
        if token not in bas:
            errors.append(f"Formularly.bas is missing {token}")
    if "formularly://edit?" in bas or "formularly://edit?" in cls:
        errors.append("Formularly VBA sources must not use the retired formularly://edit link")
    if "ActiveProtectedViewWindow" not in bas or "Enable Editing" not in bas:
        errors.append("Formularly.bas must detect Protected View and tell the user to Enable Editing")
    if "FormularlyRequireEditing" not in cls:
        errors.append("FormularlyEvents.cls must check FormularlyRequireEditing before opening an equation")
    # Constants must line up with the shared protocol.
    for required in (
        PR.PROTOCOL,
        PR.ENDPOINTS["prepare"],
        PR.ENDPOINTS["resolve"],
        PR.ENDPOINTS["to_omml"],
        PR.ENDPOINTS["take"],
        PR.DOC_VARIABLES["service"],
        PR.DOC_VARIABLES["open_mode"],
        PR.DOC_VARIABLES["last_id"],
        "eqe:v1:",
        "urn:eqe:equation:v1:",
    ):
        if required not in bas:
            errors.append(f"Formularly.bas is missing protocol constant {required}")
    for shortcut in PR.SHORTCUTS.values():
        for key in shortcut["vba_keys"]:
            if key not in bas:
                errors.append(f"Formularly.bas is missing key binding token {key}")
    if ribbon is None:
        errors.append("FormularlyRibbon.xml is missing")
    else:
        try:
            root = ET.fromstring(ribbon.encode("utf-8"))
        except ET.ParseError as exc:
            errors.append(f"FormularlyRibbon.xml is not well-formed: {exc}")
            root = None
        if root is not None:
            actions = [el.get("onAction") for el in root.iter() if el.get("onAction")]
            for action in actions:
                if action not in PR.VBA_CALLBACKS:
                    errors.append(f"ribbon onAction {action} is not a known callback")
            for cb in PR.VBA_CALLBACKS:
                if cb not in actions:
                    errors.append(f"ribbon does not expose callback {cb}")
    return errors
