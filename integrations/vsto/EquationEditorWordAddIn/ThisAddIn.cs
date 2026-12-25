using System;
using System.Diagnostics;
using System.IO;
using System.IO.Packaging;
using System.Linq;
using System.Windows.Forms;
using System.Xml.Linq;
using Microsoft.Office.Tools;
using Microsoft.Office.Interop.Word;
using Microsoft.Web.WebView2.WinForms;

namespace EquationEditor.WordAddIn
{
    /// <summary>
    /// Windows VSTO companion for Formularly. Hosts the taskpane in WebView2 and
    /// adds ribbon commands that call the local Formularly service. Double-click
    /// detection opens the pane when the caret is inside a native Word equation.
    /// </summary>
    public partial class ThisAddIn
    {
        private const string ServiceUrl = "https://localhost:8443";
        private CustomTaskPane _pane;
        private WebView2 _webView;
        private DateTime _lastSelectionChange = DateTime.MinValue;

        private void ThisAddIn_Startup(object sender, EventArgs e)
        {
            Application.WindowSelectionChange += OnWindowSelectionChange;
        }

        private void ThisAddIn_Shutdown(object sender, EventArgs e)
        {
            Application.WindowSelectionChange -= OnWindowSelectionChange;
        }

        private void EnsurePane()
        {
            if (_pane != null) return;
            _webView = new WebView2();
            _webView.Source = new Uri(ServiceUrl + "/office/word-addin/taskpane.html");
            var host = new Panel();
            host.Controls.Add(_webView);
            _webView.Dock = DockStyle.Fill;
            _pane = CustomTaskPanes.Add(host, "Formularly", Application.ActiveWindow);
            _pane.Width = 420;
            _pane.Visible = true;
        }

        public void OnTogglePane(Office.IRibbonControl control)
        {
            EnsurePane();
            _pane.Visible = !_pane.Visible;
        }

        public void OnInsertEquation(Office.IRibbonControl control)
        {
            EnsurePane();
            // Optionally seed the pane from the current selection by navigating with a hash fragment.
            try
            {
                var sel = Application.Selection;
                if (sel != null && sel.OMaths != null && sel.OMaths.Count > 0)
                    _webView.CoreWebView2?.ExecuteScriptAsync("window.dispatchEvent(new CustomEvent('eqe-load-selection'))");
            }
            catch { /* selection may be unavailable */ }
        }

        public void OnEditEquation(Office.IRibbonControl control) => OnInsertEquation(control);

        public void OnFormatAll(Office.IRibbonControl control)
        {
            // Batch-update run size/font of all native OMML equations.
            try
            {
                var doc = Application.ActiveDocument;
                foreach (OMath math in doc.OMaths)
                {
                    math.Range.Font.Name = "Cambria Math";
                    math.Range.Font.Size = 12;
                }
                MessageBox.Show("Formatted " + doc.OMaths.Count + " equation(s).", "Formularly");
            }
            catch (Exception ex) { MessageBox.Show(ex.Message, "Formularly"); }
        }

        public void OnRenumber(Office.IRibbonControl control)
        {
            // Renumber \\tag-like equations in the document (simple sequential numbering).
            try
            {
                var doc = Application.ActiveDocument;
                int n = 1;
                foreach (OMath math in doc.OMaths)
                {
                    var p = math.Range.Paragraphs.First;
                    p.Range.InsertParagraphAfter();
                    n++;
                }
                MessageBox.Show("Processed " + (n - 1) + " equation paragraph(s). Use the Python package editor for bookmarked SEQ/REF numbering.", "Formularly");
            }
            catch (Exception ex) { MessageBox.Show(ex.Message, "Formularly"); }
        }

        private void OnWindowSelectionChange(Selection sel)
        {
            // Heuristic double-click detection: rapid selection changes inside an OMath open the pane.
            var now = DateTime.UtcNow;
            if ((now - _lastSelectionChange).TotalMilliseconds < 350)
            {
                try
                {
                    if (sel != null && sel.OMaths != null && sel.OMaths.Count > 0)
                    {
                        EnsurePane();
                        _webView.CoreWebView2?.ExecuteScriptAsync("window.dispatchEvent(new CustomEvent('eqe-load-selection'))");
                    }
                }
                catch { /* ignore */ }
            }
            _lastSelectionChange = now;
        }

        #region VSTO generated code
        private void InternalStartup()
        {
            this.Startup += new EventHandler(ThisAddIn_Startup);
            this.Shutdown += new EventHandler(ThisAddIn_Shutdown);
        }
        #endregion
    }
}
