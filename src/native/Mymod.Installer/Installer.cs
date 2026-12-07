// SPDX-License-Identifier: GPL-3.0-or-later
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Security;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;

namespace Mymod.Installer
{
    internal static class SteamGame
    {
        internal static string Find(IEnumerable<string> roots)
        {
            var checkedLibraries = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (string root in roots)
            {
                if (String.IsNullOrWhiteSpace(root) || !Path.IsPathRooted(root)) continue;
                var libraries = new List<string> { root };
                string index = Path.Combine(root, "steamapps", "libraryfolders.vdf");
                if (File.Exists(index))
                {
                    try
                    {
                        // Steam's current format uses "path"; older libraries used numbered entries.
                        foreach (Match m in Regex.Matches(File.ReadAllText(index),
                                @"(?m)^\s*""(?:path|\d+)""\s+""([^""\r\n]+)""\s*$"))
                        {
                            string path = m.Groups[1].Value.Replace(@"\\", @"\");
                            if (Path.IsPathRooted(path)) libraries.Add(path);
                        }
                    }
                    catch (IOException) { }
                    catch (UnauthorizedAccessException) { }
                }
                foreach (string library in libraries)
                {
                    if (!checkedLibraries.Add(library)) continue;
                    string directory = Path.Combine(library, "steamapps", "common", "Football Manager 27");
                    if (File.Exists(Path.Combine(directory, "fm.exe"))) return Path.GetFullPath(directory);
                }
            }
            return "";
        }

        internal static string Detect()
        {
            var roots = new List<string>();
            try
            {
                roots.Add(Registry.GetValue(@"HKEY_CURRENT_USER\Software\Valve\Steam", "SteamPath", null) as string);
                roots.Add(Registry.GetValue(@"HKEY_LOCAL_MACHINE\SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath", null) as string);
                roots.Add(Registry.GetValue(@"HKEY_LOCAL_MACHINE\SOFTWARE\Valve\Steam", "InstallPath", null) as string);
            }
            catch (SecurityException) { }
            roots.Add(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), "Steam"));
            return Find(roots);
        }
    }

    internal sealed class InstallerForm : Form
    {
        private const string ReadyMessage = "安装或更新时会检查启动组件，保留已有照片和配置。";
        private readonly TextBox folder = new TextBox();
        private readonly TextBox output = new TextBox();
        private readonly Label status = new Label();
        private readonly Button browse = new Button();
        private readonly Button install = new Button();
        private readonly Button openFolder = new Button();
        private bool installing;
        private bool succeeded;

        internal InstallerForm()
        {
            Text = "FM27 球员影像室 · 安装 / 更新";
            Font = new Font("Microsoft YaHei UI", 10);
            AutoScaleMode = AutoScaleMode.Dpi;
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            ClientSize = new Size(520, 374);

            AddLabel("FM27 球员影像室", 22, 18, 476, 33).Font = new Font(Font.FontFamily, 16, FontStyle.Bold);
            AddLabel("0.7.4  ·  Windows / Steam 27.1.1.2511875", 23, 54, 476, 24).ForeColor = SystemColors.GrayText;
            AddLabel("游戏安装目录", 23, 92, 476, 24);
            folder.SetBounds(23, 120, 390, 30);
            folder.AccessibleName = "游戏安装目录";
            Controls.Add(folder);
            browse.Text = "浏览…";
            browse.SetBounds(422, 118, 76, 31);
            browse.Click += delegate
            {
                using (var dialog = new FolderBrowserDialog())
                {
                    dialog.Description = "选择包含 fm.exe 的 Football Manager 27 文件夹";
                    dialog.ShowNewFolderButton = false;
                    if (Directory.Exists(folder.Text)) dialog.SelectedPath = folder.Text;
                    if (dialog.ShowDialog(this) == DialogResult.OK)
                    {
                        folder.Text = dialog.SelectedPath;
                        Status(ReadyMessage, false);
                    }
                }
            };
            Controls.Add(browse);

            status.SetBounds(23, 165, 475, 28);
            Controls.Add(status);
            output.SetBounds(23, 196, 475, 118);
            output.Multiline = true;
            output.ReadOnly = true;
            output.ScrollBars = ScrollBars.Vertical;
            output.BorderStyle = BorderStyle.FixedSingle;
            output.AccessibleName = "安装与更新记录";
            Controls.Add(output);
            install.Text = "安装 / 更新";
            install.SetBounds(366, 327, 132, 33);
            install.Click += StartInstall;
            Controls.Add(install);
            openFolder.Text = "打开工具目录";
            openFolder.SetBounds(220, 327, 132, 33);
            openFolder.Visible = false;
            openFolder.Click += delegate
            {
                string path = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments),
                    @"Sports Interactive\FM27 Portrait Test");
                try { Process.Start(new ProcessStartInfo(path) { UseShellExecute = true }); }
                catch (Exception error) { Status(error.Message, true); }
            };
            Controls.Add(openFolder);
            AcceptButton = install;
            Shown += DetectGame;
        }

        private async void DetectGame(object sender, EventArgs args)
        {
            Status("正在查找 FM27。安装器会自动安装或更新，保留照片和配置。", false);
            string found = "";
            try { found = await Task.Run(() => SteamGame.Detect()); }
            catch (Exception) { /* Manual selection remains available. */ }
            if (IsDisposed || installing || succeeded || output.TextLength != 0) return;
            if (folder.Text.Length == 0) folder.Text = found;
            Status(folder.Text.Length == 0 ? "请选择包含 fm.exe 的目录。安装或更新会保留照片和配置。" :
                ReadyMessage, false);
        }

        private Label AddLabel(string text, int x, int y, int width, int height)
        {
            var label = new Label { Text = text };
            label.SetBounds(x, y, width, height);
            Controls.Add(label);
            return label;
        }

        private void Status(string message, bool error)
        {
            status.ForeColor = error ? Color.Firebrick : SystemColors.ControlText;
            status.Text = message;
        }

        private async void StartInstall(object sender, EventArgs args)
        {
            if (succeeded) { Close(); return; }
            if (installing) return;
            output.Clear();
            try
            {
                string target = folder.Text.Trim().Trim('"');
                if (target.Length == 0 || !Path.IsPathRooted(target) || !File.Exists(Path.Combine(target, "fm.exe")))
                    throw new InvalidOperationException("请选择包含 fm.exe 的游戏安装目录。");
                Process[] games = Process.GetProcessesByName("fm");
                foreach (var game in games) game.Dispose();
                if (games.Length != 0) throw new InvalidOperationException("请先在 FM 中保存进度并正常退出，再点“安装 / 更新”。");
                string script = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "Install.ps1");
                if (!File.Exists(script)) throw new FileNotFoundException("找不到 Install.ps1，请将整个测试包解压后再运行。");

                installing = true;
                browse.Enabled = folder.Enabled = install.Enabled = false;
                Status("正在安装或更新，请稍候。", false);
                int exitCode = await Task.Run(() => RunInstaller(script, Path.GetFullPath(target), AppendLog));
                if (exitCode != 0)
                {
                    Status("安装未完成。可复制下方记录反馈问题。", true);
                    return;
                }
                succeeded = true;
                install.Text = "完成";
                openFolder.Visible = true;
                Status("已完成。可正常启动 FM。", false);
            }
            catch (Exception error)
            {
                output.AppendText(error.Message + Environment.NewLine);
                Status("操作未完成，请查看下方记录。", true);
            }
            finally
            {
                installing = false;
                browse.Enabled = folder.Enabled = !succeeded;
                install.Enabled = true;
            }
        }

        internal static string QuotePath(string value)
        {
            // Valid Windows paths cannot contain quotes. Double any final separators before the closing quote.
            if (value.IndexOf('"') >= 0) throw new ArgumentException("路径中不能包含引号。");
            return "\"" + value + new string('\\', value.Length - value.TrimEnd('\\').Length) + "\"";
        }

        private void AppendLog(string line)
        {
            BeginInvoke((Action)(() => output.AppendText(line + Environment.NewLine)));
        }

        internal static int RunInstaller(string script, string target, Action<string> appendLog)
        {
            var info = new ProcessStartInfo
            {
                FileName = Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe"),
                Arguments = "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File " +
                            QuotePath(script) + " -GameDir " + QuotePath(target) + " -Install",
                WorkingDirectory = Path.GetDirectoryName(script),
                UseShellExecute = false,
                CreateNoWindow = true,
                WindowStyle = ProcessWindowStyle.Hidden,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8
            };
            using (var child = new Process { StartInfo = info })
            {
                DataReceivedEventHandler append = delegate(object sender, DataReceivedEventArgs line)
                {
                    if (!String.IsNullOrWhiteSpace(line.Data)) appendLog(line.Data);
                };
                child.OutputDataReceived += append;
                child.ErrorDataReceived += append;
                child.Start();
                child.BeginOutputReadLine();
                child.BeginErrorReadLine();
                child.WaitForExit();
                return child.ExitCode;
            }
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (installing)
            {
                e.Cancel = true;
                Status("正在安装或更新，请等完成后再关闭窗口。", false);
            }
            base.OnFormClosing(e);
        }

        [STAThread]
        private static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new InstallerForm());
        }
    }
}
