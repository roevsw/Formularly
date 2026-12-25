using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using Word = Microsoft.Office.Interop.Word;
using Office = Microsoft.Office.Core;

namespace EquationEditor.WordAddIn
{
    /// <summary>Word object model operations for Formularly equation pictures.</summary>
    internal sealed class FormularlyObjects
    {
        public const string TagPrefix = "eqe:v1:";
        public const string LegacyTagPrefix = "meq:";
        public const string MetaNamespacePrefix = "urn:eqe:equation:v1:";
        public const string LegacyStoreNamespace = "urn:openmath:eq:1";
        public const string ServiceVariable = "Formularly.ServiceUrl";
        public const string OpenModeVariable = "Formularly.OpenMode";
        public const string LastIdVariable = "Formularly.LastEquationId";
        public const string FontSizeVariable = "Formularly.FontSize";
        public const string ColorVariable = "Formularly.Color";
        public const string DefaultOpenMode = "panel";
        public const string OpenModePanel = "panel";
        public const string OpenModeWindow = "window";
        public const string EquationUrlPrefix = "formularly://equation/";
        public const string Protocol = "formularly-word/1";
        public const string ServiceDefault = "http://127.0.0.1:8000";

        private readonly Word.Application _app;
        public FormularlyClient Client { get; private set; }

        public FormularlyObjects(Word.Application app)
        {
            _app = app;
            Client = new FormularlyClient(ServiceUrl);
        }

        public Word.Document Document { get { return _app.ActiveDocument; } }
        public Word.Selection Selection { get { return _app.Selection; } }

        public string ServiceUrl()
        {
            string value = GetVariable(Document, ServiceVariable, ServiceDefault).Trim();
            if (value.Length == 0) value = ServiceDefault;
            return value.TrimEnd('/');
        }

        public string OpenMode()
        {
            string mode = GetVariable(Document, OpenModeVariable, DefaultOpenMode).Trim().ToLowerInvariant();
            return mode == OpenModeWindow ? OpenModeWindow : OpenModePanel;
        }

        public void SetOpenMode(string mode)
        {
            string normalized = (mode ?? "").Trim().ToLowerInvariant();
            if (normalized != OpenModeWindow) normalized = OpenModePanel;
            SetVariable(Document, OpenModeVariable, normalized);
        }

        public static string GetVariable(Word.Document doc, string name, string fallback)
        {
            if (doc == null) return fallback;
            try
            {
                foreach (Word.Variable variable in doc.Variables)
                {
                    if (string.Equals(variable.Name, name, StringComparison.OrdinalIgnoreCase))
                        return Convert.ToString(variable.Value, CultureInfo.InvariantCulture) ?? fallback;
                }
            }
            catch (Exception) { }
            return fallback;
        }

        public static void SetVariable(Word.Document doc, string name, string value)
        {
            if (doc == null) return;
            string text = value ?? "";
            if (text.Length > 255) text = text.Substring(0, 255);
            try
            {
                object nameObj = name;
                object valueObj = text;
                doc.Variables.Add(ref nameObj, ref valueObj);
            }
            catch (Exception)
            {
                try
                {
                    foreach (Word.Variable variable in doc.Variables)
                    {
                        if (string.Equals(variable.Name, name, StringComparison.OrdinalIgnoreCase))
                        {
                            variable.Value = text;
                            break;
                        }
                    }
                }
                catch (Exception) { }
            }
        }

        public static string ExtractTagId(string text)
        {
            if (string.IsNullOrEmpty(text)) return "";
            int start = text.IndexOf(TagPrefix, StringComparison.OrdinalIgnoreCase);
            int prefixLength = TagPrefix.Length;
            bool legacy = false;
            if (start < 0)
            {
                start = text.IndexOf(LegacyTagPrefix, StringComparison.OrdinalIgnoreCase);
                prefixLength = LegacyTagPrefix.Length;
                legacy = true;
            }
            if (start < 0) return "";
            var sb = new StringBuilder();
            for (int i = start + prefixLength; i < text.Length; i++)
            {
                char ch = text[i];
                if ((ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'z') ||
                    (ch >= 'A' && ch <= 'Z') || ch == '-' || ch == '_')
                    sb.Append(ch);
                else
                    break;
            }
            string id = sb.ToString();
            if (id.Length == 36 || (legacy && id.Length == 15) || id.Length == 15) return id;
            return "";
        }

        public static int ExtractTagRev(string text)
        {
            if (string.IsNullOrEmpty(text)) return 0;
            int start = text.IndexOf("#r", StringComparison.OrdinalIgnoreCase);
            if (start < 0) return 0;
            int value = 0;
            for (int i = start + 2; i < text.Length; i++)
            {
                char ch = text[i];
                if (ch >= '0' && ch <= '9')
                    value = value * 10 + (ch - '0');
                else
                    break;
            }
            return value;
        }

        public static string BookmarkName(string eqId, bool numbered)
        {
            string core = (eqId ?? "").Replace("eq_", "").Replace("-", "");
            string name = (numbered ? "meqnum_" : "meq_eq_") + core;
            return name.Length > 40 ? name.Substring(0, 40) : name;
        }

        public static Word.InlineShape SelectedInlineShape(Word.Selection sel)
        {
            if (sel == null) return null;
            try
            {
                if (sel.InlineShapes != null && sel.InlineShapes.Count >= 1)
                    return sel.InlineShapes[1];
            }
            catch (Exception) { }
            return null;
        }

        public static Word.Shape SelectedFloatingShape(Word.Selection sel)
        {
            if (sel == null) return null;
            try
            {
                if (sel.Shapes != null && sel.Shapes.Count >= 1)
                    return sel.Shapes[1];
            }
            catch (Exception) { }
            return null;
        }

        public static string EquationIdFromSelection(Word.Selection sel)
        {
            Word.InlineShape inline = SelectedInlineShape(sel);
            if (inline != null) return ExtractTagId(inline.AlternativeText);
            Word.Shape floating = SelectedFloatingShape(sel);
            if (floating != null) return ExtractTagId(floating.AlternativeText);
            return "";
        }

        public static int EquationRevFromSelection(Word.Selection sel)
        {
            Word.InlineShape inline = SelectedInlineShape(sel);
            if (inline != null) return ExtractTagRev(inline.AlternativeText);
            Word.Shape floating = SelectedFloatingShape(sel);
            if (floating != null) return ExtractTagRev(floating.AlternativeText);
            return 0;
        }

        public string ReadCustomXml(string eqId)
        {
            if (string.IsNullOrEmpty(eqId)) return "";
            try
            {
                Office.CustomXMLParts parts = Document.CustomXMLParts.SelectByNamespace(MetaNamespacePrefix + eqId);
                if (parts != null && parts.Count >= 1) return parts[1].XML;
                Office.CustomXMLParts legacy = Document.CustomXMLParts.SelectByNamespace(LegacyStoreNamespace);
                if (legacy != null)
                {
                    for (int i = 1; i <= legacy.Count; i++)
                    {
                        if (legacy[i].XML.IndexOf(eqId, StringComparison.OrdinalIgnoreCase) >= 0)
                            return legacy[i].XML;
                    }
                }
            }
            catch (Exception) { }
            return "";
        }

        public void DeleteMetadata(string eqId)
        {
            if (string.IsNullOrEmpty(eqId)) return;
            try
            {
                Office.CustomXMLParts parts = Document.CustomXMLParts.SelectByNamespace(MetaNamespacePrefix + eqId);
                if (parts == null) return;
                for (int i = parts.Count; i >= 1; i--) parts[i].Delete();
            }
            catch (Exception) { }
        }

        private void StoreMetadata(PreparedEquation prepared)
        {
            if (prepared == null || string.IsNullOrEmpty(prepared.Id)) return;
            SetVariable(Document, LastIdVariable, prepared.Id);
            if (string.IsNullOrEmpty(prepared.MetaXmlPath) || !File.Exists(prepared.MetaXmlPath)) return;
            string xml = File.ReadAllText(prepared.MetaXmlPath, Encoding.UTF8);
            if (string.IsNullOrEmpty(xml)) return;
            DeleteMetadata(prepared.Id);
            Document.CustomXMLParts.Add(xml);
        }

        public Word.InlineShape InsertInline(PreparedEquation prepared)
        {
            Word.InlineShape shape = InsertPictureAtSelection(prepared, true);
            StoreMetadata(prepared);
            return shape;
        }

        public Word.InlineShape InsertDisplay(PreparedEquation prepared, bool numbered)
        {
            Word.Selection sel = Selection;
            Word.Paragraph para = sel.Paragraphs[1];
            string text = (para.Range.Text ?? "").Replace("\r", "").Replace("\u0007", "");
            if (text.Trim().Length > 0 || para.Range.InlineShapes.Count > 0 || para.Range.Shapes.Count > 0)
            {
                sel.Collapse(Word.WdCollapseDirection.wdCollapseEnd);
                sel.TypeParagraph();
                para = sel.Paragraphs[1];
            }
            sel.Collapse(Word.WdCollapseDirection.wdCollapseStart);
            Word.InlineShape shape;
            if (numbered)
            {
                ApplyDisplayTabs(para);
                sel.TypeText("\t");
                shape = InsertPictureAtSelection(prepared, false);
                sel.TypeText("\t(");
                InsertSeqField(prepared.Id);
                sel.TypeText(")");
            }
            else
            {
                para.Alignment = Word.WdParagraphAlignment.wdAlignParagraphCenter;
                shape = InsertPictureAtSelection(prepared, false);
            }
            StoreMetadata(prepared);
            return shape;
        }

        private void ApplyDisplayTabs(Word.Paragraph para)
        {
            Word.PageSetup setup = Document.PageSetup;
            float contentWidth = (float)setup.PageWidth - (float)setup.LeftMargin - (float)setup.RightMargin;
            dynamic tabStops = para.TabStops;
            tabStops.ClearAll();
            tabStops.Add(contentWidth / 2f, Word.WdTabAlignment.wdAlignTabCenter, Word.WdTabLeader.wdTabLeaderSpaces);
            tabStops.Add(contentWidth, Word.WdTabAlignment.wdAlignTabRight, Word.WdTabLeader.wdTabLeaderSpaces);
        }

        private void InsertSeqField(string eqId)
        {
            try
            {
                Word.Selection sel = Selection;
                object text = " SEQ Equation \\* ARABIC ";
                object preserve = true;
                dynamic fields = Document.Fields;
                dynamic field = fields.Add(sel.Range, Word.WdFieldType.wdFieldEmpty, ref text, ref preserve);
                if (field != null)
                {
                    string name = BookmarkName(eqId, true);
                    object range = field.Result;
                    dynamic bookmarks = Document.Bookmarks;
                    bookmarks.Add(name, ref range);
                }
            }
            catch (Exception) { }
            dynamic moveSelection = Selection;
            moveSelection.MoveRight(Word.WdUnits.wdCharacter, 1, Word.WdMovementType.wdMove);
        }

        private Word.InlineShape InsertPictureAtSelection(PreparedEquation prepared, bool applyBaseline)
        {
            object link = false;
            object save = true;
            Word.InlineShape shape = null;
            if (!string.IsNullOrEmpty(prepared.SvgPath) && File.Exists(prepared.SvgPath))
            {
                try { shape = Selection.InlineShapes.AddPicture(prepared.SvgPath, ref link, ref save); }
                catch (Exception) { shape = null; }
            }
            if (shape == null)
            {
                if (string.IsNullOrEmpty(prepared.PngPath) || !File.Exists(prepared.PngPath))
                    throw new InvalidOperationException("The service produced no picture file for the equation.");
                shape = Selection.InlineShapes.AddPicture(prepared.PngPath, ref link, ref save);
            }
            ApplyGeometry(shape, prepared, applyBaseline);
            Selection.Collapse(Word.WdCollapseDirection.wdCollapseEnd);
            return shape;
        }

        private static void ApplyGeometry(Word.InlineShape shape, PreparedEquation prepared, bool applyBaseline)
        {
            shape.LockAspectRatio = Office.MsoTriState.msoFalse;
            if (prepared.WidthPt > 0) shape.Width = (float)prepared.WidthPt;
            if (prepared.HeightPt > 0) shape.Height = (float)prepared.HeightPt;
            shape.AlternativeText = prepared.AltText ?? "";
            try { shape.Title = "Formularly equation"; }
            catch (Exception) { }
            if (applyBaseline && prepared.PositionHalfPoints != 0)
                shape.Range.Font.Position = prepared.PositionHalfPoints / 2f;
        }

        private Word.Shape InsertFloatingPicture(PreparedEquation prepared, Word.Range anchor,
            float left, float top, float width, float height)
        {
            object link = false;
            object save = true;
            object leftObj = left;
            object topObj = top;
            object widthObj = width;
            object heightObj = height;
            object anchorObj = anchor;
            Word.Shape shape = null;
            if (!string.IsNullOrEmpty(prepared.SvgPath) && File.Exists(prepared.SvgPath))
            {
                try
                {
                    shape = Document.Shapes.AddPicture(prepared.SvgPath, ref link, ref save,
                        ref leftObj, ref topObj, ref widthObj, ref heightObj, ref anchorObj);
                }
                catch (Exception) { shape = null; }
            }
            if (shape == null)
            {
                if (string.IsNullOrEmpty(prepared.PngPath) || !File.Exists(prepared.PngPath))
                    throw new InvalidOperationException("The service produced no picture file for the equation.");
                shape = Document.Shapes.AddPicture(prepared.PngPath, ref link, ref save,
                    ref leftObj, ref topObj, ref widthObj, ref heightObj, ref anchorObj);
            }
            shape.LockAspectRatio = Office.MsoTriState.msoFalse;
            if (width > 0) shape.Width = width;
            if (height > 0) shape.Height = height;
            shape.AlternativeText = prepared.AltText ?? "";
            try { shape.Title = "Formularly equation"; }
            catch (Exception) { }
            return shape;
        }

        public string ResolveSelectionManifest(Word.Selection sel, out string altText, out string openXml)
        {
            altText = "";
            openXml = "";
            Word.InlineShape inline = SelectedInlineShape(sel);
            Word.Shape floating = inline == null ? SelectedFloatingShape(sel) : null;
            if (inline == null && floating == null) return "";
            altText = inline != null ? inline.AlternativeText : floating.AlternativeText;
            string eqId = ExtractTagId(altText);
            string customPath = "";
            if (eqId.Length > 0)
            {
                string customXml = ReadCustomXml(eqId);
                if (!string.IsNullOrEmpty(customXml))
                {
                    customPath = Client.TempFile("formularly-custom-" + eqId + ".xml");
                    File.WriteAllText(customPath, customXml, new UTF8Encoding(false));
                }
            }
            string openXmlPath = "";
            try
            {
                if (inline != null) openXml = inline.Range.WordOpenXML;
                else openXml = floating.Anchor.WordOpenXML;
            }
            catch (Exception) { openXml = ""; }
            if (!string.IsNullOrEmpty(openXml))
            {
                openXmlPath = Client.TempFile("formularly-selection-" + Guid.NewGuid().ToString("N") + ".xml");
                File.WriteAllText(openXmlPath, openXml, new UTF8Encoding(false));
            }
            return Client.Resolve(altText, customPath, openXmlPath, eqId);
        }

        public string ReadSelectionPayloadJson()
        {
            string altText;
            string openXml;
            string manifest = ResolveSelectionManifest(Selection, out altText, out openXml);
            if (!FormularlyClient.ManifestOk(manifest))
                throw new InvalidOperationException(
                    "Formularly could not read the selected equation: " + FormularlyClient.ManifestValue(manifest, "error"));
            string path = FormularlyClient.ManifestValue(manifest, "payload_json");
            if (string.IsNullOrEmpty(path) || !File.Exists(path))
                throw new InvalidOperationException("The local service did not return an equation payload.");
            return File.ReadAllText(path, Encoding.UTF8);
        }

        public void ReplaceSelected(string payloadJson)
        {
            if (string.IsNullOrWhiteSpace(payloadJson))
                throw new InvalidOperationException("There is no equation payload to insert.");
            Word.InlineShape inline = SelectedInlineShape(Selection);
            Word.Shape floating = inline == null ? SelectedFloatingShape(Selection) : null;
            if (inline == null && floating == null)
                throw new InvalidOperationException("Select a Formularly equation first.");
            bool display = payloadJson.IndexOf("\"display\":true", StringComparison.OrdinalIgnoreCase) >= 0;
            string action = "insert-inline";
            if (display)
            {
                bool numbered = inline != null && inline.Range.Paragraphs[1].Range.Fields.Count > 0;
                action = numbered ? "insert-numbered" : "insert-display";
            }
            string preparedText = Client.Prepare(payloadJson, action, action == "insert-numbered", null, null);
            PreparedEquation prepared = FormularlyClient.ParsePrepared(preparedText);
            if (!prepared.Ok) throw new InvalidOperationException(prepared.Error);
            if (inline != null)
            {
                float oldWidth = inline.Width;
                float oldHeight = inline.Height;
                inline.Range.Select();
                Selection.Collapse(Word.WdCollapseDirection.wdCollapseStart);
                Word.InlineShape replacement = InsertPictureAtSelection(prepared, action == "insert-inline");
                if (oldWidth > 0) replacement.Width = oldWidth;
                if (oldHeight > 0) replacement.Height = oldHeight;
                inline.Delete();
            }
            else
            {
                float oldLeft = floating.Left;
                float oldTop = floating.Top;
                float oldWidth = floating.Width;
                float oldHeight = floating.Height;
                Word.Range anchor = floating.Anchor;
                Word.Shape replacement = InsertFloatingPicture(prepared, anchor, oldLeft, oldTop, oldWidth, oldHeight);
                floating.Delete();
            }
            StoreMetadata(prepared);
        }

        public void UpdateSelectedFromPrepared(PreparedEquation prepared)
        {
            if (prepared == null || !prepared.Ok) return;
            Word.InlineShape inline = SelectedInlineShape(Selection);
            Word.Shape floating = inline == null ? SelectedFloatingShape(Selection) : null;
            if (inline == null && floating == null)
                throw new InvalidOperationException("Select a Formularly equation first.");
            if (inline != null)
            {
                float oldWidth = inline.Width;
                float oldHeight = inline.Height;
                inline.Range.Select();
                Selection.Collapse(Word.WdCollapseDirection.wdCollapseStart);
                Word.InlineShape replacement = InsertPictureAtSelection(prepared, prepared.Inline);
                if (oldWidth > 0) replacement.Width = oldWidth;
                if (oldHeight > 0) replacement.Height = oldHeight;
                inline.Delete();
            }
            else
            {
                float oldLeft = floating.Left;
                float oldTop = floating.Top;
                float oldWidth = floating.Width;
                float oldHeight = floating.Height;
                Word.Range anchor = floating.Anchor;
                Word.Shape replacement = InsertFloatingPicture(prepared, anchor, oldLeft, oldTop, oldWidth, oldHeight);
                floating.Delete();
            }
            StoreMetadata(prepared);
        }

        public void ConvertSelectedToWordEquation()
        {
            Word.InlineShape inline = SelectedInlineShape(Selection);
            if (inline == null)
                throw new InvalidOperationException("Select a Formularly equation first.");
            string payloadJson = ReadSelectionPayloadJson();
            bool display = payloadJson.IndexOf("\"display\":true", StringComparison.OrdinalIgnoreCase) >= 0;
            string manifest = Client.ToOmml(payloadJson, display);
            if (!FormularlyClient.ManifestOk(manifest))
                throw new InvalidOperationException(
                    "Formularly could not convert the equation: " + FormularlyClient.ManifestValue(manifest, "error"));
            string ommlPath = FormularlyClient.ManifestValue(manifest, "omml");
            if (string.IsNullOrEmpty(ommlPath) || !File.Exists(ommlPath))
                throw new InvalidOperationException("The conversion produced no equation XML.");
            string ommlXml = File.ReadAllText(ommlPath, Encoding.UTF8);
            string eqId = ExtractTagId(inline.AlternativeText);
            inline.Range.Select();
            dynamic insertSelection = Selection;
            insertSelection.InsertXML(ommlXml);
            DeleteMetadata(eqId);
        }

        public int FormatAll()
        {
            string sizeText = GetVariable(Document, FontSizeVariable, "");
            string colorText = GetVariable(Document, ColorVariable, "");
            double? fontSize = null;
            double parsed;
            if (double.TryParse(sizeText, NumberStyles.Float, CultureInfo.InvariantCulture, out parsed))
                fontSize = parsed;
            int count = 0;
            Word.Application app = _app;
            for (int i = app.ActiveDocument.InlineShapes.Count; i >= 1; i--)
            {
                Word.InlineShape shape = app.ActiveDocument.InlineShapes[i];
                if (ExtractTagId(shape.AlternativeText).Length == 0) continue;
                if (ReformatInline(shape, fontSize, colorText)) count++;
            }
            for (int i = app.ActiveDocument.Shapes.Count; i >= 1; i--)
            {
                Word.Shape shape = app.ActiveDocument.Shapes[i];
                if (ExtractTagId(shape.AlternativeText).Length == 0) continue;
                if (ReformatFloating(shape, fontSize, colorText)) count++;
            }
            return count;
        }

        private bool ReformatInline(Word.InlineShape shape, double? fontSize, string colorText)
        {
            string openXml = "";
            try { openXml = shape.Range.WordOpenXML; } catch (Exception) { }
            string eqId = ExtractTagId(shape.AlternativeText);
            string customPath = "";
            if (eqId.Length > 0)
            {
                string customXml = ReadCustomXml(eqId);
                if (!string.IsNullOrEmpty(customXml))
                {
                    customPath = Client.TempFile("formularly-custom-" + eqId + ".xml");
                    File.WriteAllText(customPath, customXml, new UTF8Encoding(false));
                }
            }
            string openXmlPath = "";
            if (!string.IsNullOrEmpty(openXml))
            {
                openXmlPath = Client.TempFile("formularly-format-" + Guid.NewGuid().ToString("N") + ".xml");
                File.WriteAllText(openXmlPath, openXml, new UTF8Encoding(false));
            }
            string manifest = Client.Resolve(shape.AlternativeText, customPath, openXmlPath, eqId);
            if (!FormularlyClient.ManifestOk(manifest)) return false;
            string payloadPath = FormularlyClient.ManifestValue(manifest, "payload_json");
            if (string.IsNullOrEmpty(payloadPath) || !File.Exists(payloadPath)) return false;
            string payloadJson = File.ReadAllText(payloadPath, Encoding.UTF8);
            bool display = payloadJson.IndexOf("\"display\":true", StringComparison.OrdinalIgnoreCase) >= 0;
            string action = "insert-inline";
            if (display)
            {
                bool numbered = shape.Range.Paragraphs[1].Range.Fields.Count > 0;
                action = numbered ? "insert-numbered" : "insert-display";
            }
            string preparedText = Client.Prepare(payloadJson, action, action == "insert-numbered", fontSize, colorText);
            PreparedEquation prepared = FormularlyClient.ParsePrepared(preparedText);
            if (!prepared.Ok) return false;
            shape.Range.Select();
            Selection.Collapse(Word.WdCollapseDirection.wdCollapseStart);
            InsertPictureAtSelection(prepared, action == "insert-inline");
            shape.Delete();
            StoreMetadata(prepared);
            return true;
        }

        private bool ReformatFloating(Word.Shape shape, double? fontSize, string colorText)
        {
            string openXml = "";
            try { openXml = shape.Anchor.WordOpenXML; } catch (Exception) { }
            string eqId = ExtractTagId(shape.AlternativeText);
            string customPath = "";
            if (eqId.Length > 0)
            {
                string customXml = ReadCustomXml(eqId);
                if (!string.IsNullOrEmpty(customXml))
                {
                    customPath = Client.TempFile("formularly-custom-" + eqId + ".xml");
                    File.WriteAllText(customPath, customXml, new UTF8Encoding(false));
                }
            }
            string openXmlPath = "";
            if (!string.IsNullOrEmpty(openXml))
            {
                openXmlPath = Client.TempFile("formularly-format-" + Guid.NewGuid().ToString("N") + ".xml");
                File.WriteAllText(openXmlPath, openXml, new UTF8Encoding(false));
            }
            string manifest = Client.Resolve(shape.AlternativeText, customPath, openXmlPath, eqId);
            if (!FormularlyClient.ManifestOk(manifest)) return false;
            string payloadPath = FormularlyClient.ManifestValue(manifest, "payload_json");
            if (string.IsNullOrEmpty(payloadPath) || !File.Exists(payloadPath)) return false;
            string payloadJson = File.ReadAllText(payloadPath, Encoding.UTF8);
            string preparedText = Client.Prepare(payloadJson, "insert-inline", false, fontSize, colorText);
            PreparedEquation prepared = FormularlyClient.ParsePrepared(preparedText);
            if (!prepared.Ok) return false;
            float left = shape.Left;
            float top = shape.Top;
            float width = shape.Width;
            float height = shape.Height;
            Word.Range anchor = shape.Anchor;
            InsertFloatingPicture(prepared, anchor, left, top, width, height);
            shape.Delete();
            StoreMetadata(prepared);
            return true;
        }

        public int Renumber()
        {
            int counter = 0;
            foreach (Word.Paragraph para in Document.Paragraphs)
            {
                bool hasEquation = false;
                foreach (Word.InlineShape shape in para.Range.InlineShapes)
                {
                    if (ExtractTagId(shape.AlternativeText).Length > 0) { hasEquation = true; break; }
                }
                if (!hasEquation) continue;
                counter++;
                foreach (Word.Field field in para.Range.Fields)
                {
                    if (field.Code.Text != null &&
                        field.Code.Text.IndexOf("SEQ Equation", StringComparison.OrdinalIgnoreCase) >= 0)
                    {
                        field.Code.Text = " SEQ Equation \\* ARABIC \\r " + counter.ToString(CultureInfo.InvariantCulture) + " ";
                        field.Update();
                    }
                }
            }
            return counter;
        }
    }
}
