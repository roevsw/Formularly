"""Windows VSTO Word add-in source generator and checker.

Emits a Visual Studio Tools for Office (VSTO) Word add-in project with:

``ThisAddIn.cs``            startup, double-click hook, side panel, ribbon bodies
``ThisAddIn.Designer.cs``   VSTO designer support types (Application, pane collection)
``FormularlyRibbon.cs``     ``IRibbonExtensibility`` implementation and callbacks
``FormularlyObjects.cs``    Word object model operations on Formularly pictures
``FormularlyClient.cs``     HTTP client and manifest parser for the local service
``Ribbon.xml``              Office 2010 custom UI ribbon
``Properties/AssemblyInfo.cs``
``EquationEditorWordAddIn.csproj``

The add-in inserts and updates Formularly pictures (SVG original with PNG
fallback), stores the lossless payload in a ``customXml`` part and the picture
metadata, reads a selection back through ``CustomXMLParts``/``Range.WordOpenXML``
and never opens Word's equation editor for a Formularly picture.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List

from . import protocol as PR

DEFAULT_SERVICE = PR.SERVICE_DEFAULT

_CS_CLIENT = r'''using System;
using System.IO;
using System.Net;
using System.Text;

namespace EquationEditor.WordAddIn
{
    /// <summary>Prepared files returned by the local Formularly automation service.</summary>
    internal sealed class PreparedEquation
    {
        public bool Ok;
        public string Error = "";
        public string Action = "";
        public string Id = "";
        public int Rev;
        public bool Inline;
        public bool Display;
        public bool Numbered;
        public string AltText = "";
        public string MetaXmlPath = "";
        public string SvgPath = "";
        public string PngPath = "";
        public string PayloadJsonPath = "";
        public string FlatOpcPath = "";
        public string OmmlPath = "";
        public string SessionDir = "";
        public double WidthPt;
        public double HeightPt;
        public double BaselinePt;
        public int PositionHalfPoints;
    }

    /// <summary>Talk to the local Formularly service using the key=value manifest.</summary>
    internal sealed class FormularlyClient
    {
        public const string Protocol = "__PROTOCOL__";
        public const string PrepareEndpoint = "__EP_PREPARE__";
        public const string ResolveEndpoint = "__EP_RESOLVE__";
        public const string ToOmmlEndpoint = "__EP_TO_OMML__";
        public const string StageEndpoint = "__EP_STAGE__";
        public const string TakeEndpoint = "__EP_TAKE__";
        public const string HealthEndpoint = "__EP_HEALTH__";

        private readonly Func<string> _baseUrl;
        private readonly string _tempFolder;

        public FormularlyClient(Func<string> baseUrl)
        {
            _baseUrl = baseUrl;
            _tempFolder = Path.Combine(Path.GetTempPath(), "formularly-word");
            Directory.CreateDirectory(_tempFolder);
        }

        public string TempFile(string name)
        {
            Directory.CreateDirectory(_tempFolder);
            return Path.Combine(_tempFolder, name);
        }

        public static string ManifestValue(string manifest, string key)
        {
            if (string.IsNullOrEmpty(manifest)) return "";
            string text = manifest.Replace("\r\n", "\n").Replace('\r', '\n');
            string[] lines = text.Split('\n');
            string prefix = key + "=";
            foreach (string line in lines)
            {
                if (line.StartsWith(prefix, StringComparison.Ordinal))
                    return line.Substring(prefix.Length).Trim();
            }
            return "";
        }

        public static bool ManifestOk(string manifest)
        {
            if (string.IsNullOrEmpty(manifest)) return false;
            string text = manifest.Replace("\r\n", "\n").Replace('\r', '\n');
            if (!text.StartsWith(Protocol + "\n", StringComparison.Ordinal)) return false;
            return ManifestValue(manifest, "ok") == "1";
        }

        public static bool ManifestBool(string manifest, string key)
        {
            string value = ManifestValue(manifest, key).ToLowerInvariant();
            return value == "1" || value == "true" || value == "yes";
        }

        public static string JsonEscape(string text)
        {
            if (text == null) return "";
            var sb = new StringBuilder(text.Length + 8);
            foreach (char ch in text)
            {
                switch (ch)
                {
                    case '\\': sb.Append("\\\\"); break;
                    case '"': sb.Append("\\\""); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (ch < 32) sb.Append("\\u").Append(((int)ch).ToString("x4"));
                        else sb.Append(ch);
                        break;
                }
            }
            return sb.ToString();
        }

        public string Post(string endpoint, string json)
        {
            string url = _baseUrl().TrimEnd('/') + endpoint;
            byte[] data = Encoding.UTF8.GetBytes(json ?? "{}");
            var request = (HttpWebRequest)WebRequest.Create(url);
            request.Method = "POST";
            request.ContentType = "application/json; charset=utf-8";
            request.Timeout = 60000;
            request.ReadWriteTimeout = 60000;
            try
            {
                using (Stream stream = request.GetRequestStream())
                    stream.Write(data, 0, data.Length);
                using (var response = (HttpWebResponse)request.GetResponse())
                using (var reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8))
                    return reader.ReadToEnd();
            }
            catch (WebException ex)
            {
                string message = (ex.Message ?? "service error").Replace("\r", " ").Replace("\n", " ");
                if (ex.Status == WebExceptionStatus.ConnectFailure ||
                    ex.Status == WebExceptionStatus.Timeout ||
                    ex.Status == WebExceptionStatus.NameResolutionFailure)
                {
                    message = "Formularly is not reachable at " + _baseUrl().TrimEnd('/') +
                        ". Start the local automation service and try again; the document was not changed.";
                }
                return "formularly-word/1\nok=0\nerror=" + message;
            }
        }

        public string Take(string host = "word", string slot = "default")
        {
            string body = "{\"protocol\":\"" + Protocol + "\",\"action\":\"take\",\"host\":\"" +
                JsonEscape(host) + "\",\"slot\":\"" + JsonEscape(slot) + "\"}";
            return Post(TakeEndpoint, body);
        }

        public string Prepare(string payloadJson, string action, bool numbered,
            double? fontSizePt, string color)
        {
            if (string.IsNullOrWhiteSpace(payloadJson))
                return "formularly-word/1\nok=0\nerror=empty payload";
            var options = new StringBuilder();
            options.Append("\"host\":\"word\",\"numbered\":").Append(numbered ? "true" : "false");
            if (fontSizePt.HasValue)
                options.Append(",\"font_size_pt\":").Append(fontSizePt.Value.ToString("0.###", System.Globalization.CultureInfo.InvariantCulture));
            if (!string.IsNullOrEmpty(color))
                options.Append(",\"color\":\"").Append(JsonEscape(color)).Append("\"");
            string body = "{\"protocol\":\"" + Protocol + "\",\"action\":\"" + JsonEscape(action) +
                "\",\"payload\":" + payloadJson + ",\"options\":{" + options + "},\"include_flatopc\":false}";
            return Post(PrepareEndpoint, body);
        }

        public string Resolve(string altText, string customXmlPath, string openXmlPath, string eqId)
        {
            string body = "{\"protocol\":\"" + Protocol + "\",\"action\":\"resolve-selection\"" +
                ",\"alt_text\":\"" + JsonEscape(altText ?? "") + "\"" +
                ",\"eq_id\":\"" + JsonEscape(eqId ?? "") + "\"" +
                ",\"custom_xml_path\":\"" + JsonEscape(customXmlPath ?? "") + "\"" +
                ",\"word_openxml_path\":\"" + JsonEscape(openXmlPath ?? "") + "\"}";
            return Post(ResolveEndpoint, body);
        }

        public string ToOmml(string payloadJson, bool display)
        {
            string body = "{\"protocol\":\"" + Protocol + "\",\"action\":\"to-omml\",\"payload\":" +
                payloadJson + ",\"display\":" + (display ? "true" : "false") + "}";
            return Post(ToOmmlEndpoint, body);
        }

        public static PreparedEquation ParsePrepared(string manifest)
        {
            var prepared = new PreparedEquation();
            prepared.Ok = ManifestOk(manifest);
            prepared.Error = ManifestValue(manifest, "error");
            prepared.Action = ManifestValue(manifest, "action");
            prepared.Id = ManifestValue(manifest, "id");
            int.TryParse(ManifestValue(manifest, "rev"), out prepared.Rev);
            prepared.Inline = ManifestBool(manifest, "inline");
            prepared.Display = ManifestBool(manifest, "display");
            prepared.Numbered = ManifestBool(manifest, "numbered");
            prepared.AltText = ManifestValue(manifest, "alt_text");
            prepared.MetaXmlPath = ManifestValue(manifest, "meta_xml");
            prepared.SvgPath = ManifestValue(manifest, "svg");
            prepared.PngPath = ManifestValue(manifest, "png");
            prepared.PayloadJsonPath = ManifestValue(manifest, "payload_json");
            prepared.FlatOpcPath = ManifestValue(manifest, "flatopc");
            prepared.OmmlPath = ManifestValue(manifest, "omml");
            prepared.SessionDir = ManifestValue(manifest, "session_dir");
            double.TryParse(ManifestValue(manifest, "width_pt"), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out prepared.WidthPt);
            double.TryParse(ManifestValue(manifest, "height_pt"), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out prepared.HeightPt);
            double.TryParse(ManifestValue(manifest, "baseline_pt"), System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out prepared.BaselinePt);
            int.TryParse(ManifestValue(manifest, "position_half_points"), out prepared.PositionHalfPoints);
            return prepared;
        }
    }
}
'''

_CS_OBJECTS = r'''using System;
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
        public const string ServiceDefault = "__SERVICE__";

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
'''

_CS_ADDIN = r'''using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;
using Microsoft.Office.Tools;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Word = Microsoft.Office.Interop.Word;
using Office = Microsoft.Office.Core;

namespace EquationEditor.WordAddIn
{
    public partial class ThisAddIn
    {
        private CustomTaskPane _pane;
        private WebView2 _webView;
        private FormularlyObjects _objects;

        internal FormularlyObjects Objects
        {
            get { return _objects ?? (_objects = new FormularlyObjects(this.Application)); }
        }

        private void ThisAddIn_Startup(object sender, EventArgs e)
        {
            this.Application.WindowBeforeDoubleClick +=
                new Word.ApplicationEvents4_WindowBeforeDoubleClickEventHandler(this.Application_WindowBeforeDoubleClick);
        }

        private void ThisAddIn_Shutdown(object sender, EventArgs e)
        {
            this.Application.WindowBeforeDoubleClick -=
                new Word.ApplicationEvents4_WindowBeforeDoubleClickEventHandler(this.Application_WindowBeforeDoubleClick);
        }

        private void Application_WindowBeforeDoubleClick(Word.Selection Sel, ref bool Cancel)
        {
            string eqId = FormularlyObjects.EquationIdFromSelection(Sel);
            if (string.IsNullOrEmpty(eqId)) return;
            Cancel = true;
            if (!RequireEditing()) return;
            int rev = FormularlyObjects.EquationRevFromSelection(Sel);
            OpenEditor(eqId, rev);
        }

        /// <summary>
        /// Word blocks embedded-object editing while a document is in Protected
        /// View. Tell the user to click Enable Editing before running the command.
        /// </summary>
        private bool RequireEditing()
        {
            try
            {
                if (this.Application.ActiveProtectedViewWindow != null)
                {
                    MessageBox.Show(
                        "This document is open in Protected View. Click Enable Editing in the yellow bar above the document, then run the Formularly command again. Word blocks embedded-object editing while the document is in Protected View.",
                        "Formularly");
                    return false;
                }
            }
            catch (Exception)
            {
                // Older Word builds may not expose ActiveProtectedViewWindow.
            }
            return true;
        }

        public void OnTogglePane(Office.IRibbonControl control)
        {
            EnsurePane();
            if (_pane != null) _pane.Visible = !_pane.Visible;
        }

        public void OnInsertInline(Office.IRibbonControl control) { if (RequireEditing()) InsertStaged("insert-inline", false); }
        public void OnInsertDisplay(Office.IRibbonControl control) { if (RequireEditing()) InsertStaged("insert-display", false); }
        public void OnInsertNumbered(Office.IRibbonControl control) { if (RequireEditing()) InsertStaged("insert-numbered", true); }

        public void OnEditSelected(Office.IRibbonControl control)
        {
            if (!RequireEditing()) return;
            string eqId = FormularlyObjects.EquationIdFromSelection(this.Application.Selection);
            if (string.IsNullOrEmpty(eqId))
            {
                MessageBox.Show("Select a Formularly equation first.", "Formularly");
                return;
            }
            int rev = FormularlyObjects.EquationRevFromSelection(this.Application.Selection);
            OpenEditor(eqId, rev);
        }

        public void OnReplaceSelected(Office.IRibbonControl control)
        {
            if (!RequireEditing()) return;
            try
            {
                string taken = Objects.Client.Take();
                if (!FormularlyClient.ManifestOk(taken))
                {
                    string takeError = FormularlyClient.ManifestValue(taken, "error");
                    if (!string.IsNullOrEmpty(takeError) && takeError.IndexOf("not reachable", StringComparison.OrdinalIgnoreCase) >= 0)
                        MessageBox.Show(takeError, "Formularly");
                    else
                        MessageBox.Show("No equation is waiting from Formularly. Stage an equation through the local automation service first.", "Formularly");
                    return;
                }
                string payloadPath = FormularlyClient.ManifestValue(taken, "payload_json");
                string payloadJson = File.ReadAllText(payloadPath, Encoding.UTF8);
                Objects.ReplaceSelected(payloadJson);
            }
            catch (Exception ex)
            {
                MessageBox.Show("Formularly: " + ex.Message, "Formularly");
            }
        }

        public void OnConvertToWordEquation(Office.IRibbonControl control)
        {
            if (!RequireEditing()) return;
            try
            {
                Objects.ConvertSelectedToWordEquation();
                MessageBox.Show("Converted to a Word equation.", "Formularly");
            }
            catch (Exception ex)
            {
                MessageBox.Show("Formularly: " + ex.Message, "Formularly");
            }
        }

        public void OnFormatAll(Office.IRibbonControl control)
        {
            if (!RequireEditing()) return;
            try
            {
                int count = Objects.FormatAll();
                MessageBox.Show("Formatted " + count + " Formularly equation(s).", "Formularly");
            }
            catch (Exception ex)
            {
                MessageBox.Show("Formularly: " + ex.Message, "Formularly");
            }
        }

        public void OnRenumber(Office.IRibbonControl control)
        {
            if (!RequireEditing()) return;
            try
            {
                int count = Objects.Renumber();
                MessageBox.Show("Numbered " + count + " display equation(s).", "Formularly");
            }
            catch (Exception ex)
            {
                MessageBox.Show("Formularly: " + ex.Message, "Formularly");
            }
        }

        private void InsertStaged(string action, bool numbered)
        {
            try
            {
                string taken = Objects.Client.Take();
                if (!FormularlyClient.ManifestOk(taken))
                {
                    string takeError = FormularlyClient.ManifestValue(taken, "error");
                    if (!string.IsNullOrEmpty(takeError) && takeError.IndexOf("not reachable", StringComparison.OrdinalIgnoreCase) >= 0)
                        MessageBox.Show(takeError, "Formularly");
                    else
                        MessageBox.Show("No equation is waiting from Formularly. Stage an equation through the local automation service first.", "Formularly");
                    return;
                }
                string payloadPath = FormularlyClient.ManifestValue(taken, "payload_json");
                string payloadJson = File.ReadAllText(payloadPath, Encoding.UTF8);
                string preparedText = Objects.Client.Prepare(payloadJson, action, numbered, null, null);
                PreparedEquation prepared = FormularlyClient.ParsePrepared(preparedText);
                if (!prepared.Ok)
                {
                    MessageBox.Show("Formularly could not prepare the equation: " + prepared.Error, "Formularly");
                    return;
                }
                if (action == "insert-inline") Objects.InsertInline(prepared);
                else Objects.InsertDisplay(prepared, numbered);
            }
            catch (Exception ex)
            {
                MessageBox.Show("Formularly: " + ex.Message, "Formularly");
            }
        }

        private void EnsurePane()
        {
            if (_pane != null) return;
            var host = new Panel();
            _webView = new WebView2();
            _webView.Dock = DockStyle.Fill;
            host.Controls.Add(_webView);
            _pane = this.CustomTaskPanes.Add(host, "Formularly", this.Application.ActiveWindow);
            _pane.Width = 460;
            _pane.Visible = true;
            InitializeWebView();
        }

        private async void InitializeWebView()
        {
            try
            {
                await _webView.EnsureCoreWebView2Async(null);
                _webView.CoreWebView2.WebMessageReceived += CoreWebView2_WebMessageReceived;
                _webView.Source = new Uri(Objects.ServiceUrl().TrimEnd('/') + "/office/word-addin/taskpane.html?automation=1");
            }
            catch (Exception ex)
            {
                _webView.Visible = false;
                MessageBox.Show("Formularly could not start the embedded browser: " + ex.Message, "Formularly");
            }
        }

        private void CoreWebView2_WebMessageReceived(object sender, CoreWebView2WebMessageReceivedEventArgs e)
        {
            string message = null;
            try { message = e.TryGetWebMessageAsString(); }
            catch (Exception) { return; }
            if (string.IsNullOrEmpty(message)) return;
            HandlePaneMessage(message);
        }

        /// <summary>Handle a JSON message from the editor pane: {"type":"...","payload":{...}}.</summary>
        internal void HandlePaneMessage(string message)
        {
            if (!RequireEditing()) return;
            try
            {
                string type = ExtractJsonString(message, "type");
                string payload = ExtractJsonValue(message, "payload");
                if (type == "insert-inline" || type == "insert-display" || type == "insert-numbered")
                {
                    bool numbered = type == "insert-numbered";
                    string preparedText = Objects.Client.Prepare(payload, type, numbered, null, null);
                    PreparedEquation prepared = FormularlyClient.ParsePrepared(preparedText);
                    if (!prepared.Ok)
                    {
                        MessageBox.Show("Formularly could not prepare the equation: " + prepared.Error, "Formularly");
                        return;
                    }
                    if (type == "insert-inline") Objects.InsertInline(prepared);
                    else Objects.InsertDisplay(prepared, numbered);
                }
                else if (type == "update-selected")
                {
                    Objects.ReplaceSelected(payload);
                }
                else if (type == "open-mode")
                {
                    string mode = ExtractJsonString(message, "mode");
                    Objects.SetOpenMode(mode);
                }
                else if (type == "edit")
                {
                    OpenEditor(ExtractJsonString(message, "id"), 0);
                }
            }
            catch (Exception ex)
            {
                MessageBox.Show("Formularly: " + ex.Message, "Formularly");
            }
        }

        private static string ExtractJsonString(string json, string key)
        {
            string value = ExtractJsonValue(json, key);
            if (value == null) return "";
            value = value.Trim();
            if (value.StartsWith("\"", StringComparison.Ordinal) && value.EndsWith("\"", StringComparison.Ordinal) && value.Length >= 2)
                value = value.Substring(1, value.Length - 2);
            return value.Replace("\\\"", "\"").Replace("\\\\", "\\");
        }

        private static string ExtractJsonValue(string json, string key)
        {
            if (string.IsNullOrEmpty(json)) return null;
            string marker = "\"" + key + "\":";
            int start = json.IndexOf(marker, StringComparison.Ordinal);
            if (start < 0) return null;
            start += marker.Length;
            while (start < json.Length && char.IsWhiteSpace(json[start])) start++;
            if (start >= json.Length) return null;
            if (json[start] == '"')
            {
                var sb = new StringBuilder();
                for (int i = start + 1; i < json.Length; i++)
                {
                    char ch = json[i];
                    if (ch == '\\' && i + 1 < json.Length)
                    {
                        sb.Append(json[i + 1]);
                        i++;
                        continue;
                    }
                    if (ch == '"') break;
                    sb.Append(ch);
                }
                return "\"" + sb + "\"";
            }
            int depth = 0;
            bool inString = false;
            for (int i = start; i < json.Length; i++)
            {
                char ch = json[i];
                if (ch == '"' && (i == 0 || json[i - 1] != '\\')) inString = !inString;
                if (inString) continue;
                if (ch == '{' || ch == '[') depth++;
                else if (ch == '}' || ch == ']')
                {
                    if (depth == 0) return json.Substring(start, i - start).Trim();
                    depth--;
                }
                else if (ch == ',' && depth == 0)
                {
                    return json.Substring(start, i - start).Trim();
                }
            }
            return json.Substring(start).Trim();
        }

        private void OpenEditor(string eqId, int rev)
        {
            string mode = Objects.OpenMode();
            string url = FormularlyObjects.EquationUrlPrefix + Uri.EscapeDataString(eqId) +
                "?" + (rev > 0 ? "rev=" + rev.ToString() + "&" : "") + "mode=" + Uri.EscapeDataString(mode);
            try
            {
                Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
            }
            catch (Exception ex)
            {
                MessageBox.Show("Formularly could not open the editor: " + ex.Message, "Formularly");
            }
            if (mode == FormularlyObjects.OpenModePanel) EnsurePane();
        }
    }
}
'''

_CS_DESIGNER = r'''// VSTO designer support types for the Word add-in project template.
namespace EquationEditor.WordAddIn
{
    public partial class ThisAddIn
    {
        private Microsoft.Office.Tools.Word.ApplicationFactory _factory;
        private Microsoft.Office.Tools.CustomTaskPaneCollection _customTaskPanes;

        internal Microsoft.Office.Tools.Word.ApplicationFactory Factory { get { return this._factory; } }
        internal Microsoft.Office.Tools.CustomTaskPaneCollection CustomTaskPanes { get { return this._customTaskPanes; } }
        public Microsoft.Office.Interop.Word.Application Application { get { return _factory.Application; } }

        private void InternalStartup()
        {
            this.Startup += new System.EventHandler(this.ThisAddIn_Startup);
            this.Shutdown += new System.EventHandler(this.ThisAddIn_Shutdown);
        }
    }

    internal sealed partial class Globals
    {
        private static ThisAddIn _thisAddIn;
        internal static ThisAddIn ThisAddIn
        {
            get { return _thisAddIn ?? (_thisAddIn = new ThisAddIn()); }
        }
    }
}
'''

_CS_RIBBON = r'''using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using Office = Microsoft.Office.Core;

namespace EquationEditor.WordAddIn
{
    [ComVisible(true)]
    public class FormularlyRibbon : Office.IRibbonExtensibility
    {
        private Office.IRibbonUI _ribbon;

        public string GetCustomUI(string ribbonID)
        {
            return LoadRibbonXml();
        }

        public void Ribbon_Load(Office.IRibbonUI ribbonUI)
        {
            _ribbon = ribbonUI;
        }

        public void OnInsertInline(Office.IRibbonControl control) { Globals.ThisAddIn.OnInsertInline(control); }
        public void OnInsertDisplay(Office.IRibbonControl control) { Globals.ThisAddIn.OnInsertDisplay(control); }
        public void OnInsertNumbered(Office.IRibbonControl control) { Globals.ThisAddIn.OnInsertNumbered(control); }
        public void OnEditSelected(Office.IRibbonControl control) { Globals.ThisAddIn.OnEditSelected(control); }
        public void OnReplaceSelected(Office.IRibbonControl control) { Globals.ThisAddIn.OnReplaceSelected(control); }
        public void OnConvertToWordEquation(Office.IRibbonControl control) { Globals.ThisAddIn.OnConvertToWordEquation(control); }
        public void OnFormatAll(Office.IRibbonControl control) { Globals.ThisAddIn.OnFormatAll(control); }
        public void OnRenumber(Office.IRibbonControl control) { Globals.ThisAddIn.OnRenumber(control); }
        public void OnTogglePane(Office.IRibbonControl control) { Globals.ThisAddIn.OnTogglePane(control); }

        private static string LoadRibbonXml()
        {
            Assembly assembly = Assembly.GetExecutingAssembly();
            using (Stream stream = assembly.GetManifestResourceStream("EquationEditor.WordAddIn.Ribbon.xml"))
            {
                if (stream == null) return "<customUI xmlns=\"http://schemas.microsoft.com/office/2009/07/customui\"/>";
                using (var reader = new StreamReader(stream))
                    return reader.ReadToEnd();
            }
        }
    }
}
'''

_CS_ASSEMBLY = r'''using System.Reflection;
using System.Runtime.InteropServices;

[assembly: AssemblyTitle("Formularly Word Add-in")]
[assembly: AssemblyDescription("Formularly equation objects in Microsoft Word")]
[assembly: AssemblyCompany("Formularly")]
[assembly: AssemblyProduct("Formularly")]
[assembly: AssemblyVersion("0.4.1.0")]
[assembly: AssemblyFileVersion("0.4.1.0")]
[assembly: ComVisible(false)]
[assembly: Guid("6b6f6b43-2a42-4f0b-8e78-6c6e7e4a1a01")]
'''

_RIBBON_XML = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<customUI xmlns="http://schemas.microsoft.com/office/2009/07/customui" onLoad="Ribbon_Load">
  <ribbon>
    <tabs>
      <tab id="tabFormularly" label="Formularly">
        <group id="grpFormularlyInsert" label="Equations">
          <button id="btnInsertInline" label="Insert Inline" size="large" imageMso="EquationInsert" onAction="OnInsertInline" screentip="Insert the staged Formularly equation inline at the cursor" />
          <button id="btnInsertDisplay" label="Insert Display" size="large" imageMso="EquationInsert" onAction="OnInsertDisplay" screentip="Insert the staged equation centred on its own line" />
          <button id="btnInsertNumbered" label="Insert Numbered" size="large" imageMso="Numbering" onAction="OnInsertNumbered" screentip="Insert the staged equation centred with a right-aligned equation number" />
          <button id="btnEditSelected" label="Edit Selected" size="large" imageMso="EditDocument" onAction="OnEditSelected" screentip="Open the selected Formularly equation in Formularly" />
          <button id="btnReplaceSelected" label="Replace Selected" size="large" imageMso="Refresh" onAction="OnReplaceSelected" screentip="Replace the selected equation with the staged equation" />
        </group>
        <group id="grpFormularlyDocument" label="Document">
          <button id="btnConvertToWord" label="Convert to Word Equation" onAction="OnConvertToWordEquation" imageMso="EquationInsert" screentip="Replace the selected Formularly equation with a plain Word equation" />
          <button id="btnFormatAll" label="Format All Equations" onAction="OnFormatAll" imageMso="FontDialog" />
          <button id="btnRenumber" label="Renumber Equations" onAction="OnRenumber" imageMso="Numbering" />
          <button id="btnTogglePane" label="Toggle Editor Pane" onAction="OnTogglePane" imageMso="TaskPane" />
        </group>
      </tab>
    </tabs>
  </ribbon>
</customUI>
'''

_CSPROJ = '''<?xml version="1.0" encoding="utf-8"?>
<Project ToolsVersion="15.0" DefaultTargets="Build" xmlns="http://schemas.microsoft.com/developer/msbuild/2003">
  <Import Project="$(MSBuildExtensionsPath)\\$(MSBuildToolsVersion)\\Microsoft.Common.props" Condition="Exists('$(MSBuildExtensionsPath)\\$(MSBuildToolsVersion)\\Microsoft.Common.props')" />
  <PropertyGroup>
    <Configuration Condition=" '$(Configuration)' == '' ">Debug</Configuration>
    <Platform Condition=" '$(Platform)' == '' ">AnyCPU</Platform>
    <ProjectGuid>{6B6F6B43-2A42-4F0B-8E78-6C6E7E4A1A01}</ProjectGuid>
    <OutputType>Library</OutputType>
    <RootNamespace>EquationEditor.WordAddIn</RootNamespace>
    <AssemblyName>EquationEditor.WordAddIn</AssemblyName>
    <TargetFrameworkVersion>v4.8</TargetFrameworkVersion>
    <LangVersion>7.3</LangVersion>
    <DefineConstants>VSTO40</DefineConstants>
    <OfficeApplication>Word</OfficeApplication>
  </PropertyGroup>
  <ItemGroup>
    <Reference Include="System" />
    <Reference Include="System.Core" />
    <Reference Include="System.Windows.Forms" />
    <Reference Include="System.Xml" />
    <Reference Include="Microsoft.CSharp" />
    <Reference Include="Microsoft.Office.Interop.Word" />
    <Reference Include="Microsoft.Office.Tools" />
    <Reference Include="Microsoft.Office.Tools.Common" />
    <Reference Include="Microsoft.Office.Tools.Word" />
    <Reference Include="Microsoft.Web.WebView2.Core" />
    <Reference Include="Microsoft.Web.WebView2.WinForms" />
    <Reference Include="Office" />
  </ItemGroup>
  <ItemGroup>
    <Compile Include="ThisAddIn.cs" />
    <Compile Include="ThisAddIn.Designer.cs" />
    <Compile Include="FormularlyRibbon.cs" />
    <Compile Include="FormularlyObjects.cs" />
    <Compile Include="FormularlyClient.cs" />
    <Compile Include="Properties\\AssemblyInfo.cs" />
  </ItemGroup>
  <ItemGroup>
    <EmbeddedResource Include="Ribbon.xml" />
  </ItemGroup>
  <Import Project="$(MSBuildToolsPath)\\Microsoft.CSharp.targets" />
  <Import Project="$(VSToolsPath)\\VSTO.targets" Condition="Exists('$(VSToolsPath)\\VSTO.targets')" />
</Project>
'''

_README = '''# Formularly Word VSTO add-in

Windows add-in for Microsoft Word (Office 2016 or later, 32-bit and 64-bit) that
inserts and edits Formularly equation pictures.

## What it does

- **Insert Inline / Insert Display / Insert Numbered** take the equation staged
  through the local automation service and insert it at the cursor. Inline
  pictures carry the baseline shift in the picture run (`Font.Position`,
  matching `w:position`); display equations get their own paragraph, centred or
  with centre/right tab stops and a `SEQ Equation` field wrapped in a `meqnum_…`
  bookmark.
- **Protected View:** every ribbon command and the double-click handler check
  `Application.ActiveProtectedViewWindow` first and show a message telling the
  user to click **Enable Editing** in the yellow bar above the document, because
  Word blocks embedded-object editing while a document is in Protected View.
- **Edit Selected** opens `formularly://equation/<id>?rev=…&mode=panel|window`; the open
  mode is stored in the document variable `Formularly.OpenMode`.
- **Double-click** is handled in `Application.WindowBeforeDoubleClick`: a picture
  whose alternative text carries `[eqe:v1:<id>#r<rev>]` cancels Word's default
  double-click action and opens the equation in Formularly. Word's own equation
  editor is never invoked for these pictures.
- **Replace Selected** takes the staged equation and swaps the picture in place,
  preserving the box size and, for floating shapes, the left/top position.
- **Convert to Word Equation** is the explicit, optional action that replaces a
  Formularly picture with native OMML through the service.
- **Format All Equations** re-renders every Formularly picture in the document
  using the `Formularly.FontSize` and `Formularly.Color` document variables.
- **Renumber Equations** restarts and updates the `SEQ Equation` fields of
  display equations.
- The side panel hosts `office/word-addin/taskpane.html` in WebView2. Messages
  from the pane use `{"type":"insert-inline|insert-display|insert-numbered|update-selected|open-mode|edit", ...}`.

## Payload carriers

Every inserted equation carries its lossless payload in three places:

1. `customXml` part rooted at `<eqe:equation>` in namespace
   `urn:eqe:equation:v1:<id>` (written with the same XML layout as the web app).
2. The picture files themselves: the SVG original stores the payload in a
   `<metadata id="formularly-eqe">` element, the PNG fallback in a `formularly`
   iTXt chunk.
3. The picture alternative text, which ends with `[eqe:v1:<id>#r<rev>]` and
   keeps the spoken description readable.

Older documents using the `meq:` tag prefix or the `urn:openmath:eq:1` store are
read as well.

## Build

1. Install Visual Studio 2022 with the **Office/SharePoint development** workload
   and the **Microsoft Office Word** VSTO component, .NET Framework 4.8.
2. Create a new **Word VSTO Add-in** project named `EquationEditor.WordAddIn`,
   targeting .NET Framework 4.8 and Word 2016+.
3. Replace the generated project files with the files in this folder. Keep the
   Visual Studio generated `ThisAddIn.Designer.cs` if the template provides a
   newer one; the copy here holds the standard designer types.
4. Add the **Microsoft.Web.WebView2** NuGet package (WinForms).
5. Build (`Release | AnyCPU`). The build produces `EquationEditor.WordAddIn.dll`
   and `.vsto`; Visual Studio registers the add-in when you press F5.

## Service

The add-in calls the local service at `__SERVICE__` (override per document with
the `Formularly.ServiceUrl` variable). This is the development automation
service; start it from the repository root with:

```
python -m equation_editor.formularly_word serve --port 8000
```

The automation endpoints live under `/api/automation/` (`prepare`,
`resolve-selection`, `to-omml`, `stage`, `take`, `health`). The installed
Formularly application uses the native own-equation OLE object and Office.js
add-in paths described in `docs/WORD-POWERPOINT.md`; these VSTO sources were
not compiled or run in real Word.

## Manual check in Word

1. Start the service, press F5 in Visual Studio, open a blank document.
2. Stage an equation through `POST /api/automation/stage`, then click
   **Formularly > Insert Inline**. Confirm the picture sits on the text baseline
   and scales with the paragraph.
3. Stage another equation and click **Insert Numbered**; confirm the centre and
   right tab stops place the equation and its number.
4. Double-click the picture: Formularly opens, and Word's equation editor does
   not appear.
5. Edit the equation, click **Replace Selected**, save, close and reopen the
   document; confirm the picture and its alternative text are unchanged.
6. Right-click the picture, choose **Edit Alt Text**, and check the spoken text
   and the `[eqe:v1:...]` anchor.
7. Use **Convert to Word Equation** on a copy; confirm native OMML appears.
'''


def render_client() -> str:
    return (
        _CS_CLIENT
        .replace("__PROTOCOL__", PR.PROTOCOL)
        .replace("__EP_PREPARE__", PR.ENDPOINTS["prepare"])
        .replace("__EP_RESOLVE__", PR.ENDPOINTS["resolve"])
        .replace("__EP_TO_OMML__", PR.ENDPOINTS["to_omml"])
        .replace("__EP_STAGE__", PR.ENDPOINTS["stage"])
        .replace("__EP_TAKE__", PR.ENDPOINTS["take"])
        .replace("__EP_HEALTH__", PR.ENDPOINTS["health"])
    )


def render_objects(service_default: str = DEFAULT_SERVICE) -> str:
    return _CS_OBJECTS.replace("__SERVICE__", service_default)


def render_addin() -> str:
    return _CS_ADDIN


def render_designer() -> str:
    return _CS_DESIGNER


def render_ribbon_class() -> str:
    return _CS_RIBBON


def render_assembly_info() -> str:
    return _CS_ASSEMBLY


def render_ribbon_xml() -> str:
    return _RIBBON_XML


def render_csproj() -> str:
    return _CSPROJ


def render_readme(service_default: str = DEFAULT_SERVICE) -> str:
    return _README.replace("__SERVICE__", service_default)


def generate_vsto(out_dir: Path | str, *, service_default: str = DEFAULT_SERVICE) -> Dict[str, Path]:
    out = Path(out_dir)
    (out / "Properties").mkdir(parents=True, exist_ok=True)
    files = {
        "ThisAddIn.cs": render_addin(),
        "ThisAddIn.Designer.cs": render_designer(),
        "FormularlyRibbon.cs": render_ribbon_class(),
        "FormularlyObjects.cs": render_objects(service_default),
        "FormularlyClient.cs": render_client(),
        "Properties/AssemblyInfo.cs": render_assembly_info(),
        "Ribbon.xml": render_ribbon_xml(),
        "EquationEditorWordAddIn.csproj": render_csproj(),
        "README.md": render_readme(service_default),
    }
    written: Dict[str, Path] = {}
    for name, text in files.items():
        target = out / name
        target.write_text(text, encoding="utf-8", newline="\n")
        written[name] = target
    return written


# ---------------------------------------------------------------------------
# Source checker
# ---------------------------------------------------------------------------

def _csharp_code_only(text: str) -> str:
    """Blank comments and string/char literals so braces can be counted."""
    out: List[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
            continue
        if ch == "@" and nxt == '"':
            i += 2
            while i < n:
                if text[i] == '"':
                    if i + 1 < n and text[i + 1] == '"':
                        i += 2
                        continue
                    i += 1
                    break
                i += 1
            out.append('""')
            continue
        if ch == '"':
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == '"':
                    i += 1
                    break
                i += 1
            out.append('""')
            continue
        if ch == "'":
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == "'":
                    i += 1
                    break
                i += 1
            out.append("''")
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def validate_vsto_sources(files: Dict[str, str]) -> List[str]:
    errors: List[str] = []
    required = (
        "ThisAddIn.cs", "ThisAddIn.Designer.cs", "FormularlyRibbon.cs",
        "FormularlyObjects.cs", "FormularlyClient.cs", "Ribbon.xml",
        "EquationEditorWordAddIn.csproj", "Properties/AssemblyInfo.cs",
    )
    for name in required:
        if name not in files:
            errors.append(f"missing VSTO file {name}")
    all_code = "\n".join(files.get(name, "") for name in required if name.endswith(".cs"))
    stripped = _csharp_code_only(all_code)
    for open_ch, close_ch in (("{", "}"), ("(", ")"), ("[", "]")):
        if stripped.count(open_ch) != stripped.count(close_ch):
            errors.append(f"C# sources have unbalanced {open_ch}{close_ch}: {stripped.count(open_ch)} vs {stripped.count(close_ch)}")
    objects = files.get("FormularlyObjects.cs", "")
    addin = files.get("ThisAddIn.cs", "")
    client = files.get("FormularlyClient.cs", "")
    ribbon_cls = files.get("FormularlyRibbon.cs", "")
    ribbon_xml = files.get("Ribbon.xml", "")
    csproj = files.get("EquationEditorWordAddIn.csproj", "")
    if "namespace EquationEditor.WordAddIn" not in all_code:
        errors.append("C# sources must use namespace EquationEditor.WordAddIn")
    for token in (
        "WindowBeforeDoubleClick", "AlternativeText", "CustomXMLParts", "Variables",
        "WordOpenXML", "InsertXML", "AddPicture", "SEQ Equation",
    ):
        if token not in all_code:
            errors.append(f"C# sources do not use Word object model call {token}")
    if "OMaths.Add" in all_code:
        errors.append("Formularly pictures must never be converted through OMaths.Add by default")
    if addin.count("WindowBeforeDoubleClick") < 3:
        errors.append("ThisAddIn.cs must subscribe, unsubscribe and handle WindowBeforeDoubleClick")
    if "ActiveProtectedViewWindow" not in addin or "Enable Editing" not in addin:
        errors.append("ThisAddIn.cs must detect Protected View and tell the user to Enable Editing")
    if addin.count("RequireEditing()") < 6:
        errors.append("ThisAddIn.cs must guard its ribbon commands and double-click handler with RequireEditing")
    for cb in PR.VSTO_CALLBACKS:
        if f"public void {cb}(Office.IRibbonControl control)" not in ribbon_cls:
            errors.append(f"FormularlyRibbon.cs is missing callback {cb}")
        if f"this.{cb}(" not in addin and f"void {cb}(Office.IRibbonControl control)" not in addin:
            errors.append(f"ThisAddIn.cs is missing method {cb}")
    for const in (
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
        if const not in client and const not in objects:
            errors.append(f"C# sources are missing protocol constant {const}")
    for source in (client, objects):
        if "formularly-word/1" not in source and "Protocol" not in source:
            errors.append("C# client must declare the manifest protocol")
    for name in (
        "ThisAddIn.cs", "ThisAddIn.Designer.cs", "FormularlyRibbon.cs",
        "FormularlyObjects.cs", "FormularlyClient.cs", "Properties\\AssemblyInfo.cs",
    ):
        if f'Compile Include="{name}"' not in csproj:
            errors.append(f"csproj does not compile {name}")
    if '<EmbeddedResource Include="Ribbon.xml" />' not in csproj:
        errors.append("csproj must embed Ribbon.xml")
    for reference in (
        "Microsoft.Office.Interop.Word", "Microsoft.Office.Tools.Word",
        "Microsoft.Web.WebView2.WinForms", "Microsoft.Web.WebView2.Core",
    ):
        if f'Reference Include="{reference}"' not in csproj:
            errors.append(f"csproj is missing reference {reference}")
    if "VSTO.targets" not in csproj or "v4.8" not in csproj:
        errors.append("csproj must target .NET Framework 4.8 with VSTO targets")
    try:
        from xml.etree import ElementTree as ET
        root = ET.fromstring(ribbon_xml.encode("utf-8"))
        actions = [el.get("onAction") for el in root.iter() if el.get("onAction")]
        for action in actions:
            if action not in PR.VSTO_CALLBACKS:
                errors.append(f"Ribbon.xml onAction {action} is not a known callback")
        for cb in PR.VSTO_CALLBACKS:
            if cb not in actions:
                errors.append(f"Ribbon.xml does not expose callback {cb}")
        if root.get("onLoad") != "Ribbon_Load":
            errors.append("Ribbon.xml must load through Ribbon_Load")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"Ribbon.xml is not well-formed: {exc}")
    if "Ribbon_Load" not in ribbon_cls:
        errors.append("FormularlyRibbon.cs must implement Ribbon_Load")
    return errors
