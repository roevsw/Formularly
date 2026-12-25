// VSTO designer support types for the Word add-in project template.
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
