// Isolated filesystem checks; never points at an installed game.
using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using Mymod.Installer;

internal static class RecoveryTests
{
    static string root, host;
    static int passed;
    const string Plugin = "BepInEx/plugins/Mymod.FM27/Mymod.FM27.dll";
    const string Ini = "; 保留这段注释\r\n[General]\r\nenabled = true ; keep\r\ntarget_assembly = BepInEx/core/BepInEx.Unity.IL2CPP.dll\r\n[Other]\r\nenabled = true\r\n";

    static void Put(string path, string value)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path));
        File.WriteAllText(path, value, new UTF8Encoding(false));
    }
    static void Assert(bool value, string message)
    {
        if (!value) throw new Exception(message);
    }
    static void Rejected(Action action, string message)
    {
        try { action(); } catch (IOException) { return; }
        throw new Exception(message);
    }
    static string Seed(string name, bool plugin)
    {
        string game = Path.Combine(root, name);
        Directory.CreateDirectory(game);
        Put(Path.Combine(game, "fm.exe"), "NOT A GAME");
        Put(Path.Combine(game, "BepInEx/LogOutput.log"), "fixture crash evidence");
        Put(Path.Combine(game, "BepInEx/plugins/AnotherMod.dll"), "third party");
        Put(Path.Combine(game, "BepInEx/config/local.mymod.fm27.cfg"), "original config");
        Put(Path.Combine(game, "games/save.fm"), "untouched save fixture");
        Put(Path.Combine(game, "graphics/portrait.png"), "untouched image fixture");
        Put(Path.Combine(game, "runtime/local/providers.json"), "private fixture");
        if (plugin) Put(Path.Combine(game, Plugin), "our plugin fixture");
        Directory.CreateDirectory(Path.Combine(game, "BepInEx/core"));
        File.Copy(Path.Combine(host, "winhttp.dll"), Path.Combine(game, "winhttp.dll"));
        File.Copy(Path.Combine(host, "BepInEx.Unity.IL2CPP.dll"), Path.Combine(game, "BepInEx/core/BepInEx.Unity.IL2CPP.dll"));
        File.WriteAllText(Path.Combine(game, "doorstop_config.ini"), Ini, new UTF8Encoding(true));
        return game;
    }
    static void Test(string name, Action action)
    {
        action(); ++passed; Console.WriteLine("PASS " + name);
    }
    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length == 1 && args[0] == "--stand-in") { Thread.Sleep(60000); return 0; }
        root = Path.GetFullPath(args[0]); host = Path.GetFullPath(args[1]);
        if (Directory.Exists(root)) throw new Exception("Use a new isolated test directory.");
        Directory.CreateDirectory(root);
        Test("disable preserves save, photos, settings, other mods and original crash log", () => {
            string game = Seed("normal", true);
            string[] protectedFiles = { "fm.exe", "games/save.fm", "graphics/portrait.png", "runtime/local/providers.json", "BepInEx/config/local.mymod.fm27.cfg", "BepInEx/plugins/AnotherMod.dll", "doorstop_config.ini", "winhttp.dll" };
            var before = protectedFiles.ToDictionary(p => p, p => File.ReadAllBytes(Path.Combine(game, p)));
            Recovery.DisablePlugin(game);
            Assert(!File.Exists(Path.Combine(game, Plugin)), "Plugin still active");
            foreach (var pair in before) Assert(File.ReadAllBytes(Path.Combine(game, pair.Key)).SequenceEqual(pair.Value), "Changed " + pair.Key);
            string backup = Recovery.BackupRoot(game);
            Assert(Directory.GetFiles(backup, "*.disabled", SearchOption.AllDirectories).Length == 1, "Missing disabled DLL");
            string firstLog = Directory.GetFiles(backup, "LogOutput.log", SearchOption.AllDirectories).Single();
            Assert(File.ReadAllText(firstLog) == "fixture crash evidence", "Missing crash log");
            Put(Path.Combine(game, "BepInEx/LogOutput.log"), "later launch");
            Recovery.DisablePlugin(game);
            Assert(File.ReadAllText(firstLog) == "fixture crash evidence", "Old evidence overwritten");
            Assert(Directory.GetFiles(backup, "*.disabled", SearchOption.AllDirectories).Length == 1, "Repeated disable altered backup");
        });
        Test("nested duplicate plugin copies are all removed from scan directory", () => {
            string game = Seed("duplicates", true);
            Put(Path.Combine(game, "BepInEx/plugins/Old/Deep/Mymod.FM27.dll"), "older plugin");
            Recovery.DisablePlugin(game);
            Assert(Directory.GetFiles(Path.Combine(game, "BepInEx/plugins"), "Mymod.FM27.dll", SearchOption.AllDirectories).Length == 0, "Duplicate active");
            Assert(Directory.GetFiles(Recovery.BackupRoot(game), "*.disabled", SearchOption.AllDirectories).Length == 2, "Missing duplicate backup");
        });
        Test("loader step requires plugin already disabled", () => {
            string game = Seed("sequence", true);
            byte[] before = File.ReadAllBytes(Path.Combine(game, "doorstop_config.ini"));
            Rejected(() => Recovery.DisableLoader(game), "Loader changed while portrait plugin active");
            Assert(before.SequenceEqual(File.ReadAllBytes(Path.Combine(game, "doorstop_config.ini"))), "INI changed on rejection");
        });
        Test("loader preserves UTF8 BOM, comments, line endings and unrelated enabled", () => {
            string game = Seed("loader", false);
            byte[] before = File.ReadAllBytes(Path.Combine(game, "doorstop_config.ini"));
            Recovery.DisableLoader(game);
            string expected = Ini.Replace("enabled = true ; keep", "enabled = false ; keep");
            byte[] body = new UTF8Encoding(true).GetPreamble().Concat(Encoding.UTF8.GetBytes(expected)).ToArray();
            Assert(body.SequenceEqual(File.ReadAllBytes(Path.Combine(game, "doorstop_config.ini"))), "INI content changed unexpectedly");
            string backup = Directory.GetFiles(Recovery.BackupRoot(game), "doorstop_config.ini", SearchOption.AllDirectories).Single();
            Assert(before.SequenceEqual(File.ReadAllBytes(backup)), "INI backup mismatch");
            Recovery.DisableLoader(game);
            Assert(Directory.GetFiles(Recovery.BackupRoot(game), "doorstop_config.ini", SearchOption.AllDirectories).Length == 1, "Repeated loader disable replaced backup");
        });
        Test("loader preserves UTF16 and rejects an unknown entry point", () => {
            string game = Seed("utf16", false);
            File.WriteAllText(Path.Combine(game, "doorstop_config.ini"), Ini, Encoding.Unicode);
            Recovery.DisableLoader(game);
            byte[] expected = Encoding.Unicode.GetPreamble().Concat(Encoding.Unicode.GetBytes(Ini.Replace("enabled = true ; keep", "enabled = false ; keep"))).ToArray();
            Assert(expected.SequenceEqual(File.ReadAllBytes(Path.Combine(game, "doorstop_config.ini"))), "UTF16 encoding changed");
            game = Seed("unknown-entry", false);
            Put(Path.Combine(game, "doorstop_config.ini"), Ini.Replace("BepInEx/core/BepInEx.Unity.IL2CPP.dll", "SomethingElse.dll"));
            Rejected(() => Recovery.DisableLoader(game), "Unknown loader accepted");
            Assert(!Directory.Exists(Recovery.BackupRoot(game)), "Unknown loader was modified");
        });
        Test("unknown proxy retained", () => {
            string game = Seed("unknown-proxy", false);
            Put(Path.Combine(game, "winhttp.dll"), "unrelated proxy");
            Rejected(() => Recovery.DisableLoader(game), "Unknown proxy accepted");
            Assert(File.ReadAllText(Path.Combine(game, "winhttp.dll")) == "unrelated proxy", "Unknown proxy changed");
        });
        Test("no plugin/runtime is safe and invalid directory is rejected", () => {
            string game = Seed("no-plugin", false);
            Recovery.DisablePlugin(game);
            string absent = Path.Combine(root, "not-game"); Directory.CreateDirectory(absent);
            Rejected(() => Recovery.DisablePlugin(absent), "Non-game directory accepted");
            Assert(Directory.GetFileSystemEntries(absent).Length == 0, "Invalid directory changed");
        });
        Test("running FM-name stand-in blocks every write", () => {
            string game = Seed("running", true);
            string standin = Path.Combine(root, "fm.exe");
            File.Copy(System.Reflection.Assembly.GetExecutingAssembly().Location, standin);
            using (var process = Process.Start(new ProcessStartInfo(standin, "--stand-in") { UseShellExecute = false, CreateNoWindow = true, WindowStyle = ProcessWindowStyle.Hidden }))
            {
                try {
                    Rejected(() => Recovery.DisablePlugin(game), "Running FM ignored");
                    Rejected(() => Recovery.DisableLoader(game), "Running FM ignored for loader");
                    Assert(File.Exists(Path.Combine(game, Plugin)) && !Directory.Exists(Recovery.BackupRoot(game)), "Wrote while running");
                } finally { if (!process.HasExited) process.Kill(); process.WaitForExit(); }
            }
        });
        Console.WriteLine("RESULT " + passed + " checks passed. Fixtures: " + root);
        return 0;
    }
}
