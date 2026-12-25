using System.IO;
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
