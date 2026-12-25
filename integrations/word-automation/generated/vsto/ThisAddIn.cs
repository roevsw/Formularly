using System;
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
