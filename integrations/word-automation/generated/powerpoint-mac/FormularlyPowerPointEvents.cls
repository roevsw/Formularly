VERSION 1.0 CLASS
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
