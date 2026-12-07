using System;
using System.IO;
using System.Threading.Tasks;
using System.Xml.Linq;
using FM.UI;
using HarmonyLib;
using SI.Core;
using UnityEngine.SceneManagement;

namespace Mymod.FM27;

// A preferences path alone can belong to yesterday's save. Keep it only when
// this process observed the load, its destination world, and the matching filename.
internal sealed record CareerLoad(string LocalName, string Folder, string Extension, int FromScene, long PreviousWrite)
{
    // AssetBundle.m_Container in 27.1.1's named GameWorld, FantasyDraftScene and IntroScene bundles.
    private const string GameWorld = "b592599db3a225f4a9902593fc8553c9";
    private const string FantasyDraft = "1a0045afacfcde946af065d6066932bd";
    private const string Intro = "41a4d0280821f304bae5891ac367fbcd";
    private static readonly string DataRoot = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "Sports Interactive", "Football Manager 27");
    private static readonly string PublishedPath = Path.Combine(DataRoot, "Preferences", "version 6", "last_saved_game.xml");
    private static readonly string WorldArchive = Path.Combine(DataRoot, "Temporary", "competition_archive.obs");
    private readonly long _beforeArchive = File.GetLastWriteTimeUtc(WorldArchive).Ticks;
    private (string Path, int Scene, long Written, Task<bool> Match)? _reload;
    // Match the same live interop wrapper without keeping an FM record alive or reusing a raw address.
    private static (string Path, WeakReference<Record> Record)? _selected;
    internal static void Install()
    {
        var harmony = new Harmony("local.mymod.fm27.careerload");
        try
        {
            harmony.PatchAll(typeof(LoadRequested));
            harmony.PatchAll(typeof(LoadError));
            harmony.PatchAll(typeof(NewWorld));
            harmony.PatchAll(typeof(FileSelected));
            // LoadSelectedGameEventContext.FillEvent shares native code with unrelated UI events.
            // A patch there can receive a different event while the user is navigating the squad.
        }
        catch (Exception error)
        {
            harmony.UnpatchSelf();
            Plugin.Instance?.Log.LogWarning("Career load observation unavailable: " + error.Message);
        }
    }

    internal static string Field(Record record, uint key) =>
        record.TryGetValue(key, out var value) && value?.DataType?.FullName == "System.String" ? value.AsString() : "";

    internal static bool IsIntro() => SceneManager.GetActiveScene().name == Intro;
    internal static bool IsWorld() => SceneManager.GetActiveScene().name is GameWorld or FantasyDraft;

    internal static string? ReadPublishedPath() =>
        (string?)XElement.Load(PublishedPath).Element("string")?.Attribute("value");

    internal static long PublishedWrite => File.GetLastWriteTimeUtc(PublishedPath).Ticks;

    internal string? ConfirmedPath(NativeClient? client = null, string? loadId = null)
    {
        var scene = SceneManager.GetActiveScene();
        if (scene.handle == FromScene || scene.name is not (GameWorld or FantasyDraft) || !scene.isLoaded ||
            Extension != ".fm" || string.IsNullOrWhiteSpace(LocalName) || Path.GetFileName(LocalName) != LocalName) return null;
        try
        {
            string? file = ReadPublishedPath();
            if (file == null || !Path.IsPathFullyQualified(file) ||
                !string.Equals(Path.GetFileName(file), LocalName + Extension, StringComparison.OrdinalIgnoreCase))
                return null;
            string path = Path.GetFullPath(file);
            if (Folder.Length > 0)
            {
                if (!Path.IsPathFullyQualified(Folder) || !string.Equals(path, Path.GetFullPath(Path.Combine(Folder, LocalName + Extension)),
                    StringComparison.OrdinalIgnoreCase)) return null;
            }
            else if (PublishedWrite == PreviousWrite)
            {
                // Reloading the same list entry need not rewrite preferences. Only
                // this load may consume the asynchronous, read-only comparison.
                if (client == null || loadId == null || !File.Exists(path)) return null;
                if (_reload == null)
                {
                    if (File.GetLastWriteTimeUtc(WorldArchive).Ticks <= _beforeArchive) return null;
                    _reload = (path, scene.handle, File.GetLastWriteTimeUtc(path).Ticks,
                        client.VerifyReload(loadId, path, LocalName + Extension));
                    return null;
                }
                var check = _reload.Value;
                if (check.Scene != scene.handle || check.Path != path || !check.Match.IsCompletedSuccessfully ||
                    !check.Match.Result || check.Written != File.GetLastWriteTimeUtc(path).Ticks) return null;
                Plugin.Instance?.Log.LogInfo("Reload verified against FM history: " + path);
            }
            return File.Exists(path) ? path : null;
        }
        catch (Exception error) when (error is IOException or System.Xml.XmlException or UnauthorizedAccessException)
        { return null; }
    }

    [HarmonyPatch(typeof(MapFileBrowserEntryToSaveReferenceEventContext), "FillEvent")]
    private static class FileSelected
    {
        private static void Postfix(MapFileBrowserEntryToSaveReferenceEventContext __instance, MapFileBrowserEntryToSaveReferenceEvent __0)
        {
            _selected = null;
            string? file = __instance.m_filePath;
            if (file != null && Path.IsPathFullyQualified(file) && file.EndsWith(".fm", StringComparison.OrdinalIgnoreCase)
                && __0.SaveGameRecord is Record record)
                _selected = (Path.GetFullPath(file), new WeakReference<Record>(record));
        }
    }

    [HarmonyPatch(typeof(LoadGameHandlerModule), "StartLoadingSave")]
    private static class LoadRequested
    {
        private static void Prefix(LoadGameHandlerModule __instance, Record saveRecord)
        {
            // Begin even if this FM version supplies an unknown record shape.
            CareerLoad? load = null;
            var selected = _selected;
            _selected = null;
            try
            {
                string name = Field(saveRecord, 0x6c67666e), folder = Field(saveRecord, 0x6667666e), extension = Field(saveRecord, 0x434e714d);
                if (folder.Length == 0 && selected is { } file && file.Record.TryGetTarget(out var original) &&
                    ReferenceEquals(original, saveRecord) &&
                    string.Equals(Path.GetFileName(file.Path), name + extension, StringComparison.OrdinalIgnoreCase))
                    folder = Path.GetDirectoryName(file.Path) ?? "";
                load = new(name, folder, extension, SceneManager.GetActiveScene().handle, PublishedWrite);
                Plugin.Instance?.Log.LogInfo($"Career load: name={name} directory={folder} extension={extension}, destination={__instance.m_nextSceneToLoad}");
            }
            catch (Exception error) { Plugin.Instance?.Log.LogWarning("Cannot read requested save: " + error.Message); }
            Plugin.Instance?.BeginCareer(load);
        }
    }

    [HarmonyPatch(typeof(LoadGameHandlerModule), "ShowErrorDialog")]
    private static class LoadError
    {
        private static void Prefix() => ResetLoad();
    }

    [HarmonyPatch(typeof(NewGameHandlerModule), "SendCreateGameEvent")]
    private static class NewWorld
    {
        private static void Prefix() => ResetLoad();
    }

    private static void ResetLoad()
    {
        _selected = null;
        Plugin.Instance?.BeginCareer(null);
    }
}
