// SPDX-License-Identifier: GPL-3.0-or-later
// Isolated Windows regression checks. Run from the project root with a complete release ZIP.
using System;
using System.IO;
using System.IO.Compression;
using System.Linq;
using Mymod.Installer;

internal static class UninstallTests
{
    static void Check(bool condition,string reason)
    {
        if (!condition) throw new Exception(reason);
    }

    static void Write(string path,string text)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path));
        File.WriteAllText(path,text);
    }

    static void Main(string[] args)
    {
        try { Run(args); }
        catch (Exception e)
        {
            Console.Error.WriteLine(e.GetType().FullName + " " + e.Message);
            Environment.ExitCode=1;
        }
    }

    static void Run(string[] args)
    {
        if (args.Length!=1 || !File.Exists("src/native/Mymod.Installer/Uninstall.cs")) throw new Exception("Run from the project root with a complete release ZIP.");
        string fixture=Path.GetFullPath("local/uninstall-test/" + Guid.NewGuid().ToString("N").Substring(0,12));
        string game=Path.Combine(fixture,"game"), documents=Path.Combine(fixture,"documents");
        string si=Path.Combine(documents,"Sports Interactive");
        string runtime=Path.Combine(si,"FM27 Portrait Test");
        string dll=Path.Combine(game,@"BepInEx\plugins\Mymod.FM27\Mymod.FM27.dll");
        string cfg=Path.Combine(game,@"BepInEx\config\local.mymod.fm27.cfg");
        Write(Path.Combine(game,"fm.exe"),"fixture");
        Write(cfg,"[Helper]\r\nProjectRoot = " + runtime + "\r\nPythonExecutable = " + Path.Combine(runtime,@"python\pythonw.exe") + "\r\n");
        using (var zip=ZipFile.OpenRead(args[0]))
        {
            foreach (var entry in zip.Entries)
            {
                string name=entry.FullName;
                string path;
                if (name=="payload/runtime.zip")
                {
                    using (var stream=entry.Open())
                    using (var payload=new ZipArchive(stream,ZipArchiveMode.Read))
                        payload.ExtractToDirectory(runtime);
                    continue;
                }
                if (name=="plugin/Mymod.FM27.dll") path=dll;
                else if (name.StartsWith("runtime/",StringComparison.Ordinal))
                    path=Path.GetFullPath(Path.Combine(runtime,name.Substring(8)));
                else continue;
                Check(path.StartsWith(fixture+"\\",StringComparison.OrdinalIgnoreCase),"Invalid fixture path");
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                entry.ExtractToFile(path);
            }
        }
        string local=Path.Combine(runtime,"local");
        string custom=Path.Combine(fixture,@"自定义\graphics");
        Write(Path.Combine(local,"portrait-roots.txt"),custom+"\n");
        Write(Path.Combine(local,"providers.json"),"fixture private settings");
        Write(Path.Combine(runtime,"my-notes.txt"),"keep unknown");
        string duplicate=Path.Combine(game,@"BepInEx\plugins\Other\Mymod.FM27.dll");
        Write(duplicate,"unknown duplicate");
        Action run=()=>Uninstaller.Run(game,documents,false,Console.WriteLine);
        bool rejected=false;
        try { run(); } catch (IOException e) { rejected=e.Message.Contains("同名"); }
        Check(rejected && File.Exists(dll),"Duplicate plugin was not rejected during preflight");
        File.Delete(duplicate);
        // Two earlier disable operations can have identical leaf names.
        string parked=null;
        for (int i=0; i<2; i++)
        {
            string runDir=Path.Combine(game,"FM27-Portraits-Recovery","20261201-123456-"+Guid.NewGuid().ToString("N"));
            Write(Path.Combine(runDir,"操作记录.txt"),@"准备移动 BepInEx\plugins\Mymod.FM27\Mymod.FM27.dll → 001-Mymod.FM27.dll.disabled");
            parked=Path.Combine(runDir,"001-Mymod.FM27.dll.disabled");
            File.Copy(dll,parked);
        }
        bool interrupted=false;
        using (File.Open(cfg,FileMode.Open,FileAccess.Read,FileShare.Read))
        {
            try { run(); } catch (IOException) { interrupted=true; }
        }
        Check(interrupted && !File.Exists(dll) && File.Exists(cfg),"Did not reach the intended recoverable failure");
        // Simulate interruption after the first copy. Retry must skip its occupied slot.
        string backup=Directory.GetDirectories(Path.Combine(si,"FM27 Portrait Backup")).Single();
        string history=Path.Combine(backup,"已停用插件");
        File.Move(Path.Combine(history,"002-Mymod.FM27.dll.disabled"),parked);
        string newMap=Path.Combine(custom,@"MymodPortraits\unexpected.png");
        Write(newMap,"simulated new mapping after interruption");
        rejected=false;
        try { run(); } catch (IOException e) { rejected=e.Message.Contains("映射"); }
        Check(rejected && File.Exists(newMap) && File.Exists(Path.Combine(runtime,"run.py")),"A new mapping was ignored on retry");
        File.Delete(newMap);
        run();
        Check(!Directory.Exists(runtime) && !File.Exists(cfg),"Retry did not finish");
        Check(Directory.GetFiles(history,"*.disabled").Length==2 && !File.Exists(parked),"Disabled copies lost or duplicated on retry");
        Check(File.ReadAllText(Path.Combine(backup,@"FM27 Portrait Test\local\providers.json"))=="fixture private settings","Private settings lost");
        Check(File.Exists(Path.Combine(backup,@"FM27 Portrait Test\my-notes.txt")),"Unknown file lost");
        Check(!File.Exists(Path.Combine(backup,".卸载中的插件凭证")),"Temporary plugin proof remained");
        run();
        Console.WriteLine("Passed duplicate plugin, file lock, new mapping after interruption, retry and repeat. " + fixture);
    }
}
