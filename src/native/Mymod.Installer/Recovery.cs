// SPDX-License-Identifier: GPL-3.0-or-later
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace Mymod.Installer
{
    public static class Recovery
    {
        const string PluginName = "Mymod.FM27.dll";
        public const string BackupFolder = "FM27-Portraits-Recovery";

        static FileAttributes? Attributes(string path)
        {
            try { return File.GetAttributes(path); }
            catch (FileNotFoundException) { return null; }
            catch (DirectoryNotFoundException) { return null; }
        }

        static bool IsLink(FileAttributes attributes)
        {
            return (attributes & FileAttributes.ReparsePoint) != 0;
        }

        static bool CheckPath(string path, bool directory)
        {
            var attributes = Attributes(path);
            if (attributes == null) return false;
            if (IsLink(attributes.Value) || ((attributes.Value & FileAttributes.Directory) != 0) != directory)
                throw new IOException("目录或文件类型异常，已停止操作：" + path);
            return true;
        }

        static string GameRoot(string path)
        {
            if (String.IsNullOrWhiteSpace(path) || !Path.IsPathRooted(path))
                throw new IOException("请选择包含 fm.exe 的 FM27 安装目录。");
            var root = new DirectoryInfo(Path.GetFullPath(path));
            // Inspect ancestors before using any file reached through the selection.
            var directories = new Stack<string>();
            for (var item = root; item != null; item = item.Parent) directories.Push(item.FullName);
            foreach (var directory in directories)
                if (!CheckPath(directory, true)) throw new DirectoryNotFoundException("找不到目录：" + directory);
            if (!CheckPath(Path.Combine(root.FullName, "fm.exe"), false))
                throw new IOException("所选目录里找不到 fm.exe，请重新选择。");
            return root.FullName;
        }

        static void CheckGameClosed()
        {
            var games = Process.GetProcessesByName("fm");
            foreach (var game in games) game.Dispose();
            if (games.Length != 0) throw new IOException("FM 正在运行。请正常退出游戏后再操作。");
        }

        public static string BackupRoot(string game)
        {
            var path = Path.Combine(GameRoot(game), BackupFolder);
            CheckPath(path, true);
            return path;
        }

        static string BeginBackup(string game, string action)
        {
            string backup = BackupRoot(game);
            Directory.CreateDirectory(backup);
            string run = Path.Combine(backup, DateTime.Now.ToString("yyyyMMdd-HHmmss") + "-" + Guid.NewGuid().ToString("N"));
            if (Attributes(run) != null) throw new IOException("备份目录已存在，请重试。");
            Directory.CreateDirectory(run);
            string log = Path.Combine(game, "BepInEx", "LogOutput.log");
            bool saved = CheckPath(Path.GetDirectoryName(log), true) && CheckPath(log, false);
            if (saved) File.Copy(log, Path.Combine(run, "LogOutput.log"), false);
            Record(run, action + Environment.NewLine + (saved ? "已备份 BepInEx/LogOutput.log" : "本次未找到 BepInEx/LogOutput.log"));
            return run;
        }

        static void Record(string run, string message)
        {
            File.AppendAllText(Path.Combine(run, "操作记录.txt"), message + Environment.NewLine, Encoding.UTF8);
        }

        static List<string> FindPlugins(string root, out bool skipped)
        {
            string host = Path.Combine(root, "BepInEx");
            string plugins = Path.Combine(host, "plugins");
            var pending = new Stack<string>();
            var targets = new List<string>();
            skipped = false;
            if (CheckPath(host, true) && CheckPath(plugins, true)) pending.Push(plugins);
            while (pending.Count > 0)
            {
                foreach (string entry in Directory.GetFileSystemEntries(pending.Pop()))
                {
                    FileAttributes attributes = File.GetAttributes(entry);
                    bool directory = (attributes & FileAttributes.Directory) != 0;
                    bool named = String.Equals(Path.GetFileName(entry), PluginName, StringComparison.OrdinalIgnoreCase);
                    if (IsLink(attributes)) { skipped |= directory || named; continue; }
                    if (directory) pending.Push(entry);
                    else if (named) targets.Add(entry);
                }
            }
            return targets;
        }

        public static string DisablePlugin(string game)
        {
            string root = GameRoot(game);
            CheckGameClosed();
            bool skipped;
            var targets = FindPlugins(root, out skipped);
            string run = BeginBackup(root, "停用头像插件");
            int index = 0;
            foreach (string target in targets)
            {
                string name = (++index).ToString("D3") + "-" + PluginName + ".disabled";
                string relative = target.Substring(root.TrimEnd(Path.DirectorySeparatorChar).Length + 1);
                Record(run, "准备移动 " + relative + " → " + name);
                CheckGameClosed();
                File.Move(target, Path.Combine(run, name));
                Record(run, "已移动 " + name);
            }
            string message = index == 0 ? "头像插件已停用（未找到可加载的插件文件）。" : "头像插件已停用。";
            if (skipped) message = "已移出 " + index + " 个头像插件文件。已跳过目录链接或同名链接，请先核对链接中的插件。";
            Record(run, message);
            return message;
        }

        // Use a reversible one-byte mapping for ASCII-compatible INI encodings.
        // UTF-16/32 use their BOM to choose the original byte order.
        static Encoding IniEncoding(byte[] data, out int prefix)
        {
            foreach (var encoding in new Encoding[] { new UTF32Encoding(true, true, true), new UTF32Encoding(false, true, true),
                    new UnicodeEncoding(true, true, true), new UnicodeEncoding(false, true, true), new UTF8Encoding(true, true) })
            {
                byte[] bom = encoding.GetPreamble();
                int i = 0;
                while (i < bom.Length && i < data.Length && data[i] == bom[i]) ++i;
                if (i == bom.Length) { prefix = i; return encoding; }
            }
            prefix = 0;
            return Encoding.GetEncoding(28591);
        }

        static byte[] DisabledIni(byte[] original)
        {
            int prefix;
            var encoding = IniEncoding(original, out prefix);
            string ini = encoding.GetString(original, prefix, original.Length - prefix);
            const RegexOptions options = RegexOptions.IgnoreCase | RegexOptions.CultureInvariant;
            bool general = false, seen = false, known = false;
            int offset = -1, length = 0;
            foreach (Match line in Regex.Matches(ini, @"[^\r\n]+"))
            {
                string value = line.Value.Trim();
                if (value.StartsWith("["))
                {
                    var section = Regex.Match(value, @"^\[([^\]]+)\]\s*(?:[;#].*)?$");
                    if (!section.Success) throw new IOException("无法识别加载器配置中的段名。");
                    general = String.Equals(section.Groups[1].Value, "General", StringComparison.OrdinalIgnoreCase);
                    if (general && seen) throw new IOException("加载器配置中存在重复的 General 段。");
                    seen |= general;
                    continue;
                }
                if (!general || value.StartsWith("#") || value.StartsWith(";")) continue;
                var item = Regex.Match(line.Value, @"^\s*(enabled|target_assembly)\s*=\s*([^;#]*?)(?:\s*[;#].*)?\s*$", options);
                if (!item.Success) continue;
                var field = item.Groups[2];
                if (String.Equals(item.Groups[1].Value, "target_assembly", StringComparison.OrdinalIgnoreCase))
                {
                    if (known || !String.Equals(field.Value.Replace('/', '\\'), @"BepInEx\core\BepInEx.Unity.IL2CPP.dll", StringComparison.OrdinalIgnoreCase))
                        throw new IOException("无法确认 BepInEx 加载入口，已停止操作。");
                    known = true;
                }
                else
                {
                    bool parsed;
                    if (offset >= 0 || !Boolean.TryParse(field.Value, out parsed)) throw new IOException("无法识别唯一的加载器 enabled 开关。");
                    offset = line.Index + field.Index;
                    length = field.Length;
                }
            }
            if (!known || offset < 0 || ini.IndexOf('\0') >= 0) throw new IOException("未找到有效的 BepInEx 加载器配置与开关。");
            if (String.Equals(ini.Substring(offset, length), "false", StringComparison.OrdinalIgnoreCase)) return null;
            byte[] body = encoding.GetBytes(ini.Remove(offset, length).Insert(offset, "false"));
            byte[] result = new byte[prefix + body.Length];
            Buffer.BlockCopy(original, 0, result, 0, prefix);
            Buffer.BlockCopy(body, 0, result, prefix, body.Length);
            return result;
        }

        public static string DisableLoader(string game)
        {
            string root = GameRoot(game);
            CheckGameClosed();
            string host = Path.Combine(root, "BepInEx");
            string core = Path.Combine(host, "core");
            string proxy = Path.Combine(root, "winhttp.dll");
            string entry = Path.Combine(core, "BepInEx.Unity.IL2CPP.dll");
            if (!CheckPath(proxy, false) || !CheckPath(host, true) || !CheckPath(core, true) ||
                !CheckPath(entry, false))
                throw new IOException("无法确认 BepInEx 加载器文件，已停止操作。");
            using (var hash = SHA256.Create())
            using (var input = File.OpenRead(proxy))
            {
                // Official x64 Doorstop proxies in be.760, be.793 and be.794, as in install_test_release.ps1.
                string digest = BitConverter.ToString(hash.ComputeHash(input)).Replace("-", "");
                if (digest != "8C6CDBC38836DEE87E3368F5DE1994D7C0CCEBF29E4CE7ABA3C0981F9375412C" &&
                    digest != "0F39399EBA05DEA9419781187AE2A6B0555AFCDF1859F1319B6213BE7729013B")
                    throw new IOException("无法识别 winhttp.dll，已保留加载器配置。");
            }
            System.Reflection.AssemblyName assembly;
            try { assembly = System.Reflection.AssemblyName.GetAssemblyName(entry); }
            catch (BadImageFormatException ex) { throw new IOException("无法读取 BepInEx 加载入口，已保留加载器配置。", ex); }
            if (assembly.Name != "BepInEx.Unity.IL2CPP" || assembly.Version != new Version(6, 0, 0, 0))
                throw new IOException("无法确认 BepInEx 6 IL2CPP 加载入口，已保留加载器配置。");
            string config = Path.Combine(root, "doorstop_config.ini");
            if (!CheckPath(config, false)) throw new IOException("未找到 doorstop_config.ini。");
            byte[] original = File.ReadAllBytes(config);
            byte[] disabled = DisabledIni(original);
            if (disabled == null) return "BepInEx 加载器已停用。";
            bool skipped;
            if (FindPlugins(root, out skipped).Count != 0)
                throw new IOException("请先停用头像插件，再从 Steam 试读原存档。");
            string run = BeginBackup(root, "停用 BepInEx 加载器");
            File.Copy(config, Path.Combine(run, "doorstop_config.ini"), false);
            string staged = Path.Combine(run, "doorstop_config.pending");
            File.WriteAllBytes(staged, disabled);
            CheckGameClosed();
            var current = File.ReadAllBytes(config);
            if (!System.Linq.Enumerable.SequenceEqual(current, original)) throw new IOException("配置文件发生变化，请重试。");
            File.Replace(staged, config, null);
            Record(run, "已将 [General] enabled 改为 false。");
            return "BepInEx 加载器已停用，所有 BepInEx 插件将暂停加载。";
        }
    }

    internal sealed class RecoveryForm : Form
    {
        readonly TextBox path = new TextBox();
        readonly TextBox status = new TextBox();
        internal RecoveryForm()
        {
            Text = "FM 球员影像室 · 安全停用";
            Font = new Font("Microsoft YaHei UI", 10);
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            AutoScaleMode = AutoScaleMode.Dpi;
            ClientSize = new Size(580, 265);
            var label = new Label { Text = "先退出 FM，再选择含有 fm.exe 的游戏安装目录。", AutoSize = true, Location = new Point(18, 16) };
            Controls.Add(label);
            path.SetBounds(18, 48, 449, 28);
            path.AccessibleName = "游戏安装目录";
            Controls.Add(path);
            AddButton("浏览…", 476, 44, 86, delegate {
                using (var dialog = new FolderBrowserDialog { Description = label.Text, ShowNewFolderButton = false })
                    if (dialog.ShowDialog(this) == DialogResult.OK) path.Text = dialog.SelectedPath;
            });
            AcceptButton = AddButton("停用头像插件", 18, 91, 137, delegate { Run(false); });
            AddButton("仍闪退：停用加载器", 164, 91, 200, delegate {
                if (MessageBox.Show(this, "仅当停用头像插件后试读仍然闪退时继续。这会暂时停用全部 BepInEx 插件。确认已退出游戏并继续？", "停用加载器",
                    MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) == DialogResult.Yes) Run(true);
            });
            AddButton("打开恢复目录", 385, 91, 177, delegate {
                try {
                    string backup = Recovery.BackupRoot(path.Text.Trim().Trim('"'));
                    if (!Directory.Exists(backup)) { status.Text = "尚未建立恢复目录。"; return; }
                    Process.Start(new ProcessStartInfo(backup) { UseShellExecute = true });
                } catch (Exception ex) { status.Text = ex.Message; }
            });
            status.SetBounds(18, 146, 544, 100);
            status.Multiline = status.ReadOnly = true;
            status.ScrollBars = ScrollBars.Vertical;
            status.AccessibleName = "操作提示";
            Controls.Add(status);
            status.Text = "先点“停用头像插件”。工具会先在本机备份已有的游戏插件日志。";
            Shown += delegate { try { path.Text = SteamGame.Detect(); } catch (Exception) { } };
        }

        Button AddButton(string label, int x, int y, int width, EventHandler click)
        {
            var button = new Button { Text = label };
            button.SetBounds(x, y, width, 36);
            button.Click += click;
            Controls.Add(button);
            return button;
        }

        void Run(bool loader)
        {
            try
            {
                string root = path.Text.Trim().Trim('"');
                string result = loader ? Recovery.DisableLoader(root) : Recovery.DisablePlugin(root);
                status.Text = result + Environment.NewLine + "从 Steam 启动 FM，先载入原存档检查。请先不要覆盖保存。";
            }
            catch (Exception ex) { status.Text = "操作未完成。" + ex.Message + Environment.NewLine + "请查看恢复目录中已有的操作记录，解决问题后可再次停用。"; }
        }

        [STAThread]
        static void Main()
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new RecoveryForm());
        }
    }
}
