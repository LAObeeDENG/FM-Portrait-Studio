// SPDX-License-Identifier: GPL-3.0-or-later
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace Mymod.Installer
{
    public static class Uninstaller
    {
        const string Product = "FM27 Portrait Test";
        const string PluginPath = @"BepInEx\plugins\Mymod.FM27\Mymod.FM27.dll";
        const string ConfigPath = @"BepInEx\config\local.mymod.fm27.cfg";
        const string Marker = ".fm27-portrait-uninstalling";
        internal const string ToolName = "卸载头像工具.exe";
        const string Timestamp = @"[0-9]{8}-[0-9]{6}-[0-9a-f]{32}";
        static readonly StringComparer Equal = StringComparer.OrdinalIgnoreCase;
        static readonly string ToolImage = typeof(Uninstaller).Assembly.Location;
        static readonly string ToolDirectory = String.IsNullOrEmpty(ToolImage) ? null : Path.GetDirectoryName(ToolImage);

        internal static string InstalledTool(string documents)
        {
            if (String.IsNullOrWhiteSpace(documents) || !Path.IsPathRooted(documents))
                throw new IOException("未能识别系统文档目录。");
            return Child(Path.GetFullPath(documents),Path.Combine("Sports Interactive",Product,ToolName));
        }

        // The short-lived Windows PowerShell process only waits and cleans up this specific temporary copy.
        // Arguments are passed through the child's environment, never interpolated into shell source.
        public static Process StartTemporaryUninstaller(string installedExe,string documents,string game)
        {
            string exe=InstalledTool(documents);
            if (!Equal.Equals(installedExe,exe) || !Regular(exe,false) || String.IsNullOrEmpty(ToolImage) ||
                !Equal.Equals(Digest(exe),Digest(ToolImage))) throw new IOException("未能确认已安装的卸载工具。");
            string temp=Path.Combine(Path.GetTempPath(),"FM27-Portraits-Uninstall-"+Guid.NewGuid().ToString("N"));
            if (Attributes(temp)!=null) throw new IOException("临时目录已存在，请重试。");
            Directory.CreateDirectory(temp);
            string worker=Child(temp,ToolName);
            try
            {
                File.Copy(exe,worker);
                if (!Equal.Equals(Digest(exe),Digest(worker))) throw new IOException("卸载工作副本核验失败。");
                const string supervisor =
                    "$ErrorActionPreference='Stop'; $dir=$env:FM27_WORKER_DIR; $name=$env:FM27_WORKER_NAME; " +
                    "$f=[IO.Path]::Combine($dir,$name); try { " +
                    "try { $p=[Diagnostics.Process]::GetProcessById([int]$env:FM27_PARENT_ID); " +
                    "if ($p.StartTime.ToUniversalTime().Ticks -eq [long]$env:FM27_PARENT_START -and !$p.WaitForExit(15000)) {exit 1} " +
                    "} catch [ArgumentException] {} catch [InvalidOperationException] {}; " +
                    "$s=New-Object Diagnostics.ProcessStartInfo; $s.FileName=$f; $s.Arguments=$env:FM27_WORKER_ARGS; " +
                    "$s.WorkingDirectory=$dir; $s.UseShellExecute=$false; $w=[Diagnostics.Process]::Start($s); $w.WaitForExit(); " +
                    "} finally { if (([IO.File]::GetAttributes($dir) -band [IO.FileAttributes]::ReparsePoint) -eq 0) { " +
                    "[IO.File]::Delete($f); [IO.Directory]::Delete($dir) } }";
                var start=new ProcessStartInfo {
                    FileName=Path.Combine(Environment.SystemDirectory,@"WindowsPowerShell\v1.0\powershell.exe"),
                    Arguments="-NoLogo -NoProfile -NonInteractive -Command \""+supervisor+"\"",
                    WorkingDirectory=Path.GetTempPath(),UseShellExecute=false,CreateNoWindow=true,WindowStyle=ProcessWindowStyle.Hidden
                };
                start.EnvironmentVariables["FM27_WORKER_DIR"]=temp;
                start.EnvironmentVariables["FM27_WORKER_NAME"]=ToolName;
                start.EnvironmentVariables["FM27_WORKER_ARGS"]=String.IsNullOrEmpty(game) ? "" : "--game "+InstallerForm.QuotePath(game);
                using (var here=Process.GetCurrentProcess())
                {
                    start.EnvironmentVariables["FM27_PARENT_ID"]=here.Id.ToString();
                    start.EnvironmentVariables["FM27_PARENT_START"]=here.StartTime.ToUniversalTime().Ticks.ToString();
                }
                return Process.Start(start);
            }
            catch
            {
                if (Regular(worker,false)) File.Delete(worker);
                if (Regular(temp,true) && !Directory.EnumerateFileSystemEntries(temp).Any()) Directory.Delete(temp);
                throw;
            }
        }

        public sealed class Catalog
        {
            public Dictionary<string,string[]> runtime { get; set; }
            public string[] plugins { get; set; }
        }

        static Catalog ReadCatalog()
        {
            using (var stream = typeof(Uninstaller).Assembly.GetManifestResourceStream("KnownFiles.json"))
            using (var reader = new StreamReader(stream, Encoding.UTF8))
                return new JavaScriptSerializer().Deserialize<Catalog>(reader.ReadToEnd());
        }

        static FileAttributes? Attributes(string path)
        {
            try { return File.GetAttributes(path); }
            catch (DirectoryNotFoundException) { return null; }
            catch (FileNotFoundException) { return null; }
        }

        // Check ancestors first, including directory junctions. Never follow a user-supplied link.
        static bool Regular(string path, bool directory)
        {
            string parent = Path.GetDirectoryName(path);
            if (!String.IsNullOrEmpty(parent) && !Regular(parent, true)) return false;
            var a = Attributes(path);
            if (!a.HasValue) return false;
            if ((a.Value & FileAttributes.ReparsePoint) != 0 || ((a.Value & FileAttributes.Directory) != 0) != directory)
                throw new IOException("发现链接或文件类型异常，请核对：" + path);
            return true;
        }

        static string Child(string parent, string relative)
        {
            string path = Path.GetFullPath(Path.Combine(parent, relative));
            if (!path.StartsWith(parent.TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase))
                throw new IOException("路径超出卸载范围。");
            return path;
        }

        static string Digest(string path)
        {
            using (var hash = SHA256.Create())
            using (var file = File.OpenRead(path))
                return BitConverter.ToString(hash.ComputeHash(file)).Replace("-", "").ToLowerInvariant();
        }

        static void Closed()
        {
            var processes = Process.GetProcessesByName("fm");
            foreach (var p in processes) p.Dispose();
            if (processes.Length != 0) throw new IOException("请正常退出 FM 后重新卸载。");
        }

        static void CheckOtherPlugins(string game,string standard)
        {
            string plugins=Child(game,@"BepInEx\plugins");
            if (!Regular(plugins,true)) return;
            var pending=new Stack<string>();
            pending.Push(plugins);
            while (pending.Count>0)
                foreach (string entry in Directory.EnumerateFileSystemEntries(pending.Pop()))
                {
                    var a=File.GetAttributes(entry);
                    if (Equal.Equals(Path.GetFileName(entry),"Mymod.FM27.dll") && !Equal.Equals(entry,standard))
                        throw new IOException("其他位置也有同名头像插件，请先核对：" + entry);
                    if ((a & (FileAttributes.Directory|FileAttributes.ReparsePoint))==FileAttributes.Directory) pending.Push(entry);
                }
        }

        static IEnumerable<string> MappingDirectories(string si,string runtime)
        {
            var roots=new HashSet<string>(Equal) { Child(si,@"Football Manager 27\graphics") };
            string record=Child(runtime,@"local\portrait-roots.txt");
            if (Regular(record,false))
                foreach (string root in File.ReadAllLines(record,new UTF8Encoding(false,true)))
                {
                    if (!Regex.IsMatch(root,@"^[A-Za-z]:\\.+\\graphics\z",RegexOptions.IgnoreCase) ||
                        !Equal.Equals(root,Path.GetFullPath(root)))
                        throw new IOException("头像路径记录无效，请保留资料并核对。");
                    roots.Add(root);
                }
            foreach (string root in roots)
            {
                yield return Child(root,"MymodPortraits");
                yield return Child(Path.GetDirectoryName(root),"MymodPortraits-Inactive");
            }
        }

        static void CheckNoNewMappings(string si,string runtime)
        {
            foreach (string path in MappingDirectories(si,runtime))
            {
                if (!Regular(path,true)) continue;
                foreach (string entry in Directory.EnumerateFileSystemEntries(path))
                {
                    // A never-used folder may contain just the backend's empty lock.
                    if (Equal.Equals(Path.GetFileName(path),"MymodPortraits") &&
                        Equal.Equals(Path.GetFileName(entry),".portrait.lock") &&
                        Regular(entry,false) && new FileInfo(entry).Length==0) continue;
                    throw new IOException("撤下头像后游戏目录又出现了映射。请保留资料并核对，勿继续清理。");
                }
            }
        }

        // Check after removing our own plugin. Even an unknown non-DLL file or a link
        // may belong to a different mod, so only empty directory trees are safe.
        static bool EmptyPluginTree(string path)
        {
            if (!Regular(path,true)) return true;
            var pending=new Stack<string>();
            pending.Push(path);
            while (pending.Count!=0)
                foreach (string entry in Directory.EnumerateFileSystemEntries(pending.Pop()))
                {
                    if ((File.GetAttributes(entry) & (FileAttributes.Directory | FileAttributes.ReparsePoint)) != FileAttributes.Directory)
                        return false;
                    pending.Push(entry);
                }
            return true;
        }

        static bool Original(string path,string hash)
        {
            return Regular(path,false) && Equal.Equals(Digest(path),hash);
        }

        static bool ArchiveOwnedLoader(string game,string backup)
        {
            // Only the original be.760 distribution is eligible. A matching proxy
            // alone is also common in shared installations and proves no ownership.
            const string proxyHash="8c6cdbc38836dee87e3368f5de1994d7c0ccebf29e4ce7aba3c0981f9375412c";
            const string doorstop46="0f39399eba05dea9419781187ae2a6b0555afcdf1859f1319b6213be7729013b";
            string owner=Child(game,@"BepInEx\config\local.mymod.fm27.host-owner");
            string proxy=Child(game,"winhttp.dll");
            if (!Regular(owner,false) || new FileInfo(owner).Length>4096) return false;
            string[] lines=File.ReadAllLines(owner);
            if (lines.Length!=3 || lines[0]!="FM-Portrait-Studio-host-v1" || !Equal.Equals(lines[1],game) ||
                !Equal.Equals(lines[2],proxyHash) ||
                !Original(Child(game,"doorstop_config.ini"),"7daebb02054747faee66c875a778e0e8d54dad24dd460e1fb69aa31378d9ea8f") ||
                !Original(Child(game,@"BepInEx\core\BepInEx.Core.dll"),"2140016880411b956956b7af86777d306a79204e0115c1f63ac7c8b06cee6501") ||
                !Original(Child(game,@"BepInEx\core\BepInEx.Unity.IL2CPP.dll"),"7c559639cc21d67a0ee1142b19b3465eb9597fc4991284893920ee5ec9fefebd") ||
                !EmptyPluginTree(Child(game,@"BepInEx\plugins")) || !EmptyPluginTree(Child(game,@"BepInEx\patchers")) ||
                !Original(proxy,proxyHash) || Regular(backup,false)) return false;

            // Match Find-Doorstop in the installer. An unrelated DXGI overlay is not a second loader.
            string version=Child(game,"version.dll");
            if (Regular(version,false))
            {
                string hash=Digest(version);
                if (hash==proxyHash || hash==doorstop46) return false;
            }
            if (Original(Child(game,"dxgi.dll"),doorstop46)) return false;

            string directory=Path.GetDirectoryName(backup);
            Directory.CreateDirectory(directory);
            if (!Regular(directory,true)) return false;
            Closed();
            File.Move(proxy,backup);
            return true;
        }

        static void RestoreStartup(string game,Action<string> report)
        {
            // Loader cleanup is optional. A locked file, junction or missing evidence
            // must leave the loader untouched without failing the completed uninstall.
            try
            {
                string backup=Child(game,@"FM27-Portraits-Recovery\影像室加载器\winhttp.dll.disabled");
                if (ArchiveOwnedLoader(game,backup))
                {
                    report("已停用影像室独用的加载器。启动文件备份：" + backup);
                    return;
                }
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            report("未改动加载器。若仍闪退，请退出 FM，打开完整包中的“安全停用头像工具.exe”，点“仍闪退：停用加载器”。这会暂停全部 BepInEx 插件。");
        }

        static FileStream LockLocal(string runtime)
        {
            string local = Child(runtime, "local");
            if (!Regular(local, true)) return null;
            string path = Child(local, "server.lock");
            Regular(path, false);
            FileStream stream = null;
            try
            {
                stream = File.Open(path, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.ReadWrite);
                stream.Lock(0, 1);
                return stream;
            }
            catch (IOException)
            {
                if (stream != null) stream.Dispose();
                throw new IOException("后台仍在使用个人资料，或资料锁无法访问。请等游戏和影像室后台退出后重试。");
            }
        }

        static void CheckConfig(string path, string runtime)
        {
            bool helper = false, found = false;
            var settings = new Dictionary<string,string>(Equal);
            foreach (string raw in File.ReadLines(path))
            {
                string line = raw.Trim();
                if (line.StartsWith("#") || line.StartsWith(";") || line.Length == 0) continue;
                if (line.StartsWith("["))
                {
                    helper = Equal.Equals(line, "[Helper]");
                    if (helper && found) throw new IOException("插件配置包含重复的 Helper 段。");
                    found |= helper;
                    continue;
                }
                int eq = line.IndexOf('=');
                if (!helper || eq < 0) continue;
                string key = line.Substring(0, eq).Trim();
                if (settings.ContainsKey(key)) throw new IOException("插件配置含重复设置。");
                settings.Add(key,line.Substring(eq+1).Trim());
            }
            string root, python;
            if (!settings.TryGetValue("ProjectRoot",out root) || !Equal.Equals(root.TrimEnd('\\'),runtime) ||
                !settings.TryGetValue("PythonExecutable",out python) || !Equal.Equals(python,Child(runtime,@"python\pythonw.exe")))
                throw new IOException("所选插件未绑定标准朋友版后台。请核对所选目录。");
        }

        static List<string> RecoveryCopies(string game, Catalog catalog)
        {
            var files = new List<string>();
            string root = Child(game, "FM27-Portraits-Recovery");
            if (!Regular(root,true)) return files;
            foreach (string run in Directory.EnumerateDirectories(root))
            {
                if (!Regex.IsMatch(Path.GetFileName(run), "^(?:hotfix-)?" + Timestamp + "$") ||
                    (File.GetAttributes(run) & FileAttributes.ReparsePoint) != 0) continue;
                string log = Child(run, "操作记录.txt");
                if (!Regular(log,false)) continue;
                foreach (var line in File.ReadLines(log))
                {
                    var match = Regex.Match(line, @"^(?:准备移动|已备份) " + Regex.Escape(PluginPath) +
                        @" → ([0-9]{3,}-Mymod\.FM27\.dll\.disabled)$",RegexOptions.IgnoreCase);
                    if (!match.Success) continue;
                    string path = Child(run,match.Groups[1].Value);
                    if (Regular(path,false) && catalog.plugins.Contains(Digest(path)) && !files.Contains(path)) files.Add(path);
                }
            }
            return files;
        }

        static string ProgramSource(string runtime, Catalog catalog, string relative)
        {
            string[] allowed = catalog.runtime[relative];
            foreach (string candidate in ToolDirectory==null ? new[]{runtime} : new[]{runtime, Path.Combine(ToolDirectory,"runtime")})
            {
                string path = Child(candidate,relative);
                if (KnownFile(candidate,path) && allowed.Contains(Digest(path))) return path;
            }
            return null;
        }

        // Use only verified code in this private directory. Unknown files from a player's installation
        // are preserved without importing their modules, cached Python bytecode or path configuration.
        static void WithPortraitTool(string runtime, Catalog catalog, Action<string,string> action)
        {
            string temp = Path.Combine(Path.GetTempPath(),"fm27-uninstall-" + Guid.NewGuid().ToString("N"));
            if (Attributes(temp) != null) throw new IOException("临时目录已存在，请重试。");
            Directory.CreateDirectory(temp);
            var created = new List<string>();
            string payloadPath = ToolDirectory==null ? null : Child(ToolDirectory, @"payload\runtime.zip");
            ZipArchive payload = null;
            try
            {
                Directory.CreateDirectory(Child(temp,"python"));
                Directory.CreateDirectory(Child(temp,"mymod"));
                foreach (var entry in catalog.runtime)
                {
                    string rel = entry.Key;
                    if (!Regex.IsMatch(rel,@"^python/[^/]+\.(?:exe|pyd|dll|zip)$",RegexOptions.IgnoreCase) &&
                        !Regex.IsMatch(rel,@"^mymod/(?:__init__|locking|fm|career_portraits)\.py$")) continue;
                    string src = ProgramSource(runtime,catalog,rel);
                    string dest = Child(temp,rel);
                    if (src != null)
                    {
                        created.Add(dest);
                        File.Copy(src,dest);
                    }
                    else
                    {
                        if (payload == null)
                        {
                            if (payloadPath==null || !Regular(payloadPath,false)) continue;
                            payload = ZipFile.OpenRead(payloadPath);
                        }
                        var packed = payload.GetEntry(rel);
                        if (packed == null) continue;
                        created.Add(dest);
                        using (var input = packed.Open())
                        using (var output = File.Open(dest,FileMode.CreateNew,FileAccess.Write)) input.CopyTo(output);
                    }
                    if (!entry.Value.Contains(Digest(dest))) throw new IOException("临时运行组件核验失败。");
                }
                string pth = Child(temp,"python/python313._pth");
                created.Add(pth);
                File.WriteAllText(pth,"python313.zip\r\n.\r\n..\r\n",Encoding.ASCII);
                string script = Child(temp,"UninstallPortraits.py");
                created.Add(script);
                using (var src = typeof(Uninstaller).Assembly.GetManifestResourceStream("UninstallPortraits.py"))
                using (var dst = File.Open(script,FileMode.CreateNew,FileAccess.Write)) src.CopyTo(dst);
                foreach (string required in new[]{"python/python.exe","python/python313.dll","python/python313.zip","mymod/__init__.py",
                        "mymod/fm.py","mymod/locking.py","mymod/career_portraits.py"})
                    if (!File.Exists(Child(temp,required))) throw new IOException("缺少原版卸载所需组件。请从完整安装包的解压目录运行卸载工具。");
                action(Child(temp,"python/python.exe"),script);
            }
            finally
            {
                if (payload != null) payload.Dispose();
                foreach (string file in created) if (File.Exists(file)) File.Delete(file);
                foreach (string dir in new[]{Child(temp,"python"),Child(temp,"mymod"),temp})
                    if (Directory.Exists(dir) && !Directory.EnumerateFileSystemEntries(dir).Any()) Directory.Delete(dir);
            }
        }

        static void Portraits(string python,string script,string runtime,string graphics,bool apply,Action<string> report)
        {
            var start = new ProcessStartInfo {
                FileName=python, WorkingDirectory=Path.GetDirectoryName(script),
                Arguments="-I -B -S -X utf8 " + InstallerForm.QuotePath(script) + " --runtime " + InstallerForm.QuotePath(runtime)
                    + " --graphics " + InstallerForm.QuotePath(graphics) + (apply ? " --apply" : ""),
                CreateNoWindow=true, UseShellExecute=false, RedirectStandardOutput=true, RedirectStandardError=true,
                StandardOutputEncoding=Encoding.UTF8, StandardErrorEncoding=Encoding.UTF8
            };
            using (var process = Process.Start(start))
            {
                var output = process.StandardOutput.ReadToEndAsync();
                var error = process.StandardError.ReadToEndAsync();
                process.WaitForExit();
                if (process.ExitCode != 0)
                {
                    string message = error.Result.Trim();
                    if (message.Length == 0 || message.Length > 250 || message.Contains("\n")) message = "请核对头像目录与备份，或从完整安装包的解压目录重试。";
                    throw new IOException("头像处理未完成。" + message);
                }
                var data = new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(output.Result);
                if (!data.ContainsKey("status") || !Object.Equals(data["status"],"ok")) throw new IOException("未收到头像处理确认。");
                if (apply) report("已撤下游戏头像映射。活动头像 " + data["active"] + " 个，其他生涯头像 " + data["inactive"] + " 个。");
            }
        }

        static readonly Regex Personal = new Regex(
            @"^(?:(?:state|careers|providers|native-settings|environment)\.json|server\.lock|" +
            @"candidates/[a-f0-9]{32}/(?:portrait\.png|original\.bin|record\.json)|(?:team_kits|original_portraits)/[a-f0-9]{32}\.png|" +
            @"generation_jobs/[a-f0-9]{32}/(?:(?:job|input|connection)\.json(?:\.[a-f0-9]{32}\.tmp)?|result\.(?:bin|tmp)|(?:reference|game-portrait|kit)\.png)|" +
            @"backups/" + Timestamp + @"/(?:manifest\.json|config\.xml|portrait(?:-[a-f0-9]{16})?\.png)|runtime/helper\.log(?:\.[0-9]+)?|" +
            @"uninstall-portraits/(?:[a-f0-9]{32}/)?(?:active|inactive/[a-f0-9]{32})/(?:r-)?[0-9]+/(?:config\.xml|portrait(?:-[a-f0-9]{16})?\.png))\z",
            RegexOptions.CultureInvariant | RegexOptions.IgnoreCase);

        // Walk the fixed local directory only. Unrecognized entries and all links go into the backup.
        static int ErasePersonal(string local)
        {
            if (!Regular(local,true)) return 0;
            int count = 0;
            var pending = new Stack<string>();
            pending.Push(local);
            while (pending.Count > 0)
            {
                string dir = pending.Pop();
                foreach (var entry in Directory.EnumerateFileSystemEntries(dir))
                {
                    var attr = File.GetAttributes(entry);
                    if ((attr & FileAttributes.ReparsePoint) != 0) continue;
                    string rel = entry.Substring(local.Length+1).Replace('\\','/');
                    if ((attr & FileAttributes.Directory) != 0)
                    {
                        string top = rel.Split('/')[0];
                        if (new[]{"candidates","team_kits","original_portraits","generation_jobs","backups","runtime","uninstall-portraits"}.Contains(top))
                            pending.Push(entry);
                    }
                    else if (!Equal.Equals(rel,"server.lock") && Personal.IsMatch(rel)) { File.Delete(entry); ++count; }
                }
            }
            return count;
        }

        static void WithdrawnOutsidePersonal(string runtime,bool erase)
        {
            string holding=Child(runtime,@"local\uninstall-portraits");
            if (!Regular(holding,true)) return;
            if (erase)
            {
                // Only prune empty, recognized holding directories after erasing recognized files.
                var walk=new Stack<string>();
                var dirs=new Stack<string>();
                walk.Push(holding);
                while (walk.Count!=0)
                {
                    string parent=walk.Pop();
                    dirs.Push(parent);
                    foreach (var dir in Directory.EnumerateDirectories(parent))
                    {
                        string rel=dir.Substring(holding.Length+1).Replace('\\','/');
                        if ((File.GetAttributes(dir)&FileAttributes.ReparsePoint)==0 &&
                            Regex.IsMatch(rel,@"^(?:[a-f0-9]{32}|(?:[a-f0-9]{32}/)?(?:active(?:/(?:r-)?[0-9]+)?|inactive(?:/[a-f0-9]{32}(?:/(?:r-)?[0-9]+)?)?))$"))
                            walk.Push(dir);
                    }
                }
                foreach (var dir in dirs)
                    if (!Directory.EnumerateFileSystemEntries(dir).Any()) Directory.Delete(dir);
                if (!Directory.Exists(holding)) return;
            }
            string target=Child(runtime,"withdrawn-portraits");
            if (Attributes(target)!=null) throw new IOException("withdrawn-portraits 已有其他文件，请先移开该同名项目再重试。");
            Directory.Move(holding,target);
        }

        static string[] ReadMarker(string path,string game,string runtime)
        {
            if (!Regular(path,false)) return null;
            string[] parts = File.ReadAllLines(path);
            if (parts.Length != 5 || parts[0] != "FM27-Portraits-Uninstall-v1" || !Equal.Equals(parts[1],game) ||
                !Equal.Equals(parts[2],runtime) || !Regex.IsMatch(parts[3],"^uninstalled-" + Timestamp + "$") ||
                (parts[4] != "begin" && parts[4] != "files"))
                throw new IOException("找到不匹配的卸载记录，请保留现状并核对目录。");
            return parts;
        }

        static void WriteMarker(string path,string[] values,bool update)
        {
            string tmp = path + "-" + Guid.NewGuid().ToString("N");
            try
            {
                File.WriteAllLines(tmp,values,Encoding.UTF8);
                if (update) File.Replace(tmp,path,null); else File.Move(tmp,path);
            }
            finally { if (File.Exists(tmp)) File.Delete(tmp); }
        }

        public static void Run(string game,string documents,bool erasePersonal,Action<string> report)
        {
            using (var gate = new Mutex(false,@"Local\FM27-Portraits-Native-Hotfix"))
            {
                bool acquired;
                try { acquired=gate.WaitOne(0); } catch (AbandonedMutexException) { acquired=true; }
                if (!acquired) throw new IOException("另一项影像室维护操作正在运行。");
                try { RunLocked(game,documents,erasePersonal,report); }
                finally { gate.ReleaseMutex(); }
            }
        }

        static void RunLocked(string game,string documents,bool erasePersonal,Action<string> report)
        {
            Closed();
            if (String.IsNullOrWhiteSpace(game) || !Path.IsPathRooted(game) ||
                String.IsNullOrWhiteSpace(documents) || !Path.IsPathRooted(documents))
                throw new IOException("请选择完整的游戏目录，确认系统文档目录可以访问。");
            game=Path.GetFullPath(game).TrimEnd('\\');
            string si=Child(Path.GetFullPath(documents),"Sports Interactive");
            if (Attributes(Child(si,".fm27-portrait-update.json")).HasValue)
                throw new IOException("上次更新未完成，请先重新运行安装 / 更新工具恢复。");
            string runtime=Child(si,Product);
            string plugin=Child(game,PluginPath);
            string cfg=Child(game,ConfigPath);
            if (!Regular(Child(game,"fm.exe"),false)) throw new IOException("所选目录里找不到 fm.exe。");
            CheckOtherPlugins(game,plugin);
            bool present = Regular(plugin,false);
            bool configured = Regular(cfg,false);
            if (!Regular(runtime,true))
            {
                if (present || configured) throw new IOException("后台目录缺失，无法确认完整安装。");
                report("未发现已安装的影像室。"); return;
            }
            var catalog=ReadCatalog();
            if (present && !catalog.plugins.Contains(Digest(plugin))) throw new IOException("现有插件与已知朋友包不符，已停止。");
            if (configured) CheckConfig(cfg,runtime);
            string marker=Child(runtime,Marker);
            string[] receipt=ReadMarker(marker,game,runtime);
            var disabled=RecoveryCopies(game,catalog);
            if (receipt == null && (!configured || (!present && disabled.Count == 0)))
                throw new IOException("未能核实朋友版的安装归属。");
            if (receipt == null)
                receipt=new[]{"FM27-Portraits-Uninstall-v1",game,runtime,"uninstalled-"+DateTime.Now.ToString("yyyyMMdd-HHmmss")+"-"+Guid.NewGuid().ToString("N"),"begin"};
            string baseDir=Child(si,"FM27 Portrait Backup");
            string archive=Child(baseDir,receipt[3]);
            string archivedCfg=Child(archive,"影像室插件设置.cfg");
            string witness=Child(archive,".卸载中的插件凭证");
            Regular(baseDir,true);
            bool archiveExists=Regular(archive,true);
            bool continuing=Regular(marker,false);
            if (archiveExists && !continuing) throw new IOException("备份目录已存在，请重试。");
            string savedRuntime=Child(archive,Product);
            // This Framework executable uses Windows' legacy directory/file name limits.
            // Directory.Move enforces the directory limit later than GetFullPath does.
            if (savedRuntime.Length>=248 || savedRuntime.Length+1+Marker.Length>=260)
                throw new IOException("系统文档中的备份路径超出 Windows 路径长度限制，无法归档。请保留当前安装并联系测试包提供者。");
            if (Attributes(savedRuntime) != null) throw new IOException("归档目标已存在，请核对上次卸载记录。");
            if (receipt[4]=="files")
            {
                if (!configured)
                {
                    if (!Regular(archivedCfg,false)) throw new IOException("卸载记录缺少原插件配置凭据。");
                    CheckConfig(archivedCfg,runtime);
                }
                if (!present && disabled.Count==0 && (!Regular(witness,false) || !catalog.plugins.Contains(Digest(witness))))
                    throw new IOException("卸载记录缺少已核实的原插件凭据。");
            }
            using (LockLocal(runtime)) { }
            if (receipt[4] == "begin")
            {
                if (!configured || (!present && disabled.Count == 0)) throw new IOException("现有安装与上次卸载记录不匹配。");
                string graphics=Child(si,@"Football Manager 27\graphics");
                bool hasMappings=false;
                foreach (string path in MappingDirectories(si,runtime)) hasMappings |= Regular(path,true);
                if (Attributes(Child(runtime,"withdrawn-portraits"))!=null &&
                    (Attributes(Child(runtime,@"local\uninstall-portraits"))!=null || hasMappings))
                    throw new IOException("withdrawn-portraits 已有其他文件，请先移开该同名项目再重试。");
                WithPortraitTool(runtime,catalog,delegate(string python,string script) {
                    Portraits(python,script,runtime,graphics,false,report);
                    if (!continuing) WriteMarker(marker,receipt,false);
                    Closed();
                    Portraits(python,script,runtime,graphics,true,report);
                });
                receipt[4]="files";
                WriteMarker(marker,receipt,true);
            }
            Closed();
            CheckOtherPlugins(game,plugin);
            CheckNoNewMappings(si,runtime);
            Directory.CreateDirectory(archive);
            string local=Child(runtime,"local");
            int programs=0;
            using (LockLocal(runtime))
            {
                if (!Regular(witness,false)) File.Copy(present ? plugin : disabled.First(),witness);
                if (!catalog.plugins.Contains(Digest(witness))) throw new IOException("归档中的原插件凭据无法核实。");
                if (Regular(plugin,false))
                {
                    if (!catalog.plugins.Contains(Digest(plugin))) throw new IOException("插件在卸载期间已变化。");
                    File.Delete(plugin);
                    string parent=Path.GetDirectoryName(plugin);
                    if (!Directory.EnumerateFileSystemEntries(parent).Any()) Directory.Delete(parent);
                }
                // Nesting the recovery run ID inside the archive can exceed MAX_PATH.
                string history=Child(archive,"已停用插件");
                int number=0;
                foreach (string file in disabled)
                {
                    if (!Regular(history,true)) Directory.CreateDirectory(history);
                    if (!catalog.plugins.Contains(Digest(file))) throw new IOException("已停用插件在卸载期间发生变化。");
                    string target;
                    do { target=Child(history,(++number).ToString("D3")+"-Mymod.FM27.dll.disabled"); }
                    while (Regular(target,false));
                    File.Move(file,target);
                }
                if (Regular(cfg,false))
                {
                    CheckConfig(cfg,runtime);
                    File.Move(cfg,archivedCfg);
                }
                var directories=new HashSet<string>(Equal);
                foreach (var pair in catalog.runtime)
                {
                    // Keep the installed tool available if an interrupted uninstall must be resumed.
                    if (Equal.Equals(pair.Key,ToolName)) continue;
                    string file=Child(runtime,pair.Key);
                    if (KnownFile(runtime,file) && pair.Value.Contains(Digest(file)))
                    {
                        File.Delete(file); ++programs;
                        for (string dir=Path.GetDirectoryName(file); !Equal.Equals(dir,runtime); dir=Path.GetDirectoryName(dir))
                            directories.Add(dir);
                    }
                }
                foreach (string dir in directories.OrderByDescending(d=>d.Length))
                    if (!Directory.EnumerateFileSystemEntries(dir).Any()) Directory.Delete(dir);
                if (erasePersonal) report("已删除 " + ErasePersonal(local) + " 个已识别个人资料文件。");
                WithdrawnOutsidePersonal(runtime,erasePersonal);
                report("已卸载活动插件和后台，移除 " + programs + " 个原版程序文件。");
            }
            Closed();
            CheckNoNewMappings(si,runtime);
            if (erasePersonal && Regular(Child(local,"server.lock"),false)) File.Delete(Child(local,"server.lock"));
            if (!Regular(archive,true) || !Regular(runtime,true)) throw new IOException("归档目录发生变化，请核对。");
            Directory.Move(runtime,savedRuntime);
            string rootsRecord=Child(savedRuntime,@"local\portrait-roots.txt");
            if (erasePersonal && Regular(rootsRecord,false)) File.Delete(rootsRecord);
            string archivedTool=Child(savedRuntime,ToolName);
            if (KnownFile(savedRuntime,archivedTool))
            {
                string hash=Digest(archivedTool);
                string[] versions;
                if ((!String.IsNullOrEmpty(ToolImage) && Equal.Equals(hash,Digest(ToolImage))) ||
                    (catalog.runtime.TryGetValue(ToolName,out versions) && versions.Contains(hash)))
                    File.Delete(archivedTool);
            }
            File.Delete(Child(savedRuntime,Marker));
            File.Delete(witness);
            report("卸载完成。其他插件和存档已保留。");
            report((erasePersonal ? "手动导出及其他保留文件：" : "个人资料和其他保留文件：") + archive);
            RestoreStartup(game,report);
        }

        static bool KnownFile(string root,string file)
        {
            if (!Regular(root,true)) return false;
            string current=root;
            string rel=Path.GetDirectoryName(file).Substring(root.Length).TrimStart('\\');
            if (rel.Length>0) foreach (string part in rel.Split('\\'))
            {
                current=Path.Combine(current,part);
                var attr=Attributes(current);
                if (!attr.HasValue || (attr.Value & FileAttributes.ReparsePoint) != 0 || (attr.Value & FileAttributes.Directory) == 0)
                    return false;
            }
            var fileAttr=Attributes(file);
            return fileAttr.HasValue && (fileAttr.Value & (FileAttributes.Directory | FileAttributes.ReparsePoint)) == 0;
        }
    }

    internal sealed class UninstallForm : Form
    {
        readonly TextBox folder = new TextBox();
        readonly TextBox result = new TextBox();
        readonly CheckBox erase = new CheckBox();
        readonly Button browse = new Button();
        readonly Button uninstall = new Button();
        readonly Action<string, bool, Action<string>> remove;
        bool working;

        internal UninstallForm(Action<string, bool, Action<string>> remove,string initialGame=null)
        {
            this.remove = remove;
            Text = "FM 球员影像室 · 卸载";
            Font = new Font("Microsoft YaHei UI", 10);
            AutoScaleMode = AutoScaleMode.Dpi;
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            ClientSize = new Size(570, 360);
            Controls.Add(new Label { Text = "正常退出 FM，确认游戏安装目录后即可卸载。", AutoSize = true, Location = new Point(18, 16) });
            folder.SetBounds(18, 48, 440, 30);
            folder.AccessibleName = "游戏安装目录";
            folder.Text = initialGame ?? "";
            Controls.Add(folder);
            browse.Text = "浏览…";
            browse.SetBounds(468, 45, 84, 34);
            browse.Click += delegate
            {
                using (var dialog = new FolderBrowserDialog { Description = "选择包含 fm.exe 的文件夹", ShowNewFolderButton = false })
                {
                    if (Directory.Exists(folder.Text)) dialog.SelectedPath = folder.Text;
                    if (dialog.ShowDialog(this) == DialogResult.OK) folder.Text = dialog.SelectedPath;
                }
            };
            Controls.Add(browse);
            erase.Text = "同时删除影像室个人资料（含照片、API Key 和历史记录）";
            erase.SetBounds(18, 89, 533, 32);
            Controls.Add(erase);
            uninstall.Text = "卸载影像室";
            uninstall.SetBounds(18, 136, 137, 36);
            uninstall.Click += StartUninstall;
            Controls.Add(uninstall);
            var label = new Label { Text = "卸载结果", AutoSize = true, Location = new Point(18, 192) };
            Controls.Add(label);
            result.SetBounds(18, 221, 534, 119);
            result.ReadOnly = result.Multiline = true;
            result.ScrollBars = ScrollBars.Vertical;
            result.AccessibleName = label.Text;
            result.Text = "默认保留个人资料。手动导出、其他文件和游戏存档始终保留。";
            Controls.Add(result);
            Shown += async delegate
            {
                if (folder.Text.Length!=0) return;
                string detected;
                try { detected = await Task.Run(() => SteamGame.Detect()); }
                catch (Exception) { return; }
                if (!IsDisposed && !working && folder.Text.Length == 0) folder.Text = detected;
            };
        }

        async void StartUninstall(object sender, EventArgs args)
        {
            string selected = folder.Text.Trim().Trim('"');
            bool erasePersonal = erase.Checked;
            if (String.IsNullOrWhiteSpace(selected))
            {
                result.Text = "请选择包含 fm.exe 的游戏安装目录。";
                return;
            }
            string confirm = erasePersonal
                ? "确认卸载影像室并删除其个人资料？此项会删除照片、API Key 和历史记录。"
                : "确认卸载影像室？照片、API Key 和历史记录将保留。";
            confirm += Environment.NewLine + "确认由影像室独用的加载器将备份并停用，共享加载器保持不变。";
            if (MessageBox.Show(this, confirm, Text, MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
                MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
            working = true;
            browse.Enabled = folder.Enabled = erase.Enabled = uninstall.Enabled = false;
            result.Text = "正在核对安装文件…" + Environment.NewLine;
            try { await Task.Run(() => remove(selected, erasePersonal, line => Invoke((Action)(() => Append(line))))); }
            catch (Exception ex) { Append("卸载未完成。" + ex.Message); }
            finally
            {
                working = false;
                browse.Enabled = folder.Enabled = erase.Enabled = uninstall.Enabled = true;
            }
        }

        void Append(string line) { result.AppendText(line + Environment.NewLine); }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (working) { e.Cancel = true; return; }
            base.OnFormClosing(e);
        }

        [STAThread]
        static int Main(string[] args)
        {
            string documents=Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments);
            string image=typeof(Uninstaller).Assembly.Location;
            if (args.Length!=0 && (args.Length!=2 || args[0]!="--game")) return 2;
            try
            {
                string game=args.Length==2 ? args[1] : null;
                if (String.Equals(image,Uninstaller.InstalledTool(documents),StringComparison.OrdinalIgnoreCase))
                {
                    using (Uninstaller.StartTemporaryUninstaller(image,documents,game)) { }
                    return 0;
                }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new UninstallForm((selected, erase, report) => Uninstaller.Run(selected,documents,erase,report),game));
                return 0;
            }
            catch (Exception ex)
            {
                MessageBox.Show(ex.Message,"FM 球员影像室 · 卸载",MessageBoxButtons.OK,MessageBoxIcon.Warning);
                return 1;
            }
        }
    }
}
