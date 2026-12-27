using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

class EasyECOLauncher {
    [STAThread]
    static void Main(string[] args) {
        try {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string app = Path.Combine(root,"app");
            string options = "-E -s -B -X utf8 desktop.py";
            if (args.Length > 0 && File.Exists(args[0]) && Path.GetExtension(args[0]).ToLowerInvariant()==".eprj3")
                options += " \"" + Path.GetFullPath(args[0]) + "\"";
            ProcessStartInfo info = new ProcessStartInfo(Path.Combine(root,"runtime","pythonw.exe"),options);
            info.WorkingDirectory = app;
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            Process.Start(info);
        } catch(Exception e) {
            MessageBox.Show(e.Message, "EasyECO", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
