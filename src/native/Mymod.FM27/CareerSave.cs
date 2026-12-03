using System;
using System.IO;
using System.Text.RegularExpressions;
using FM.GamePlugin;
using FM.UI;
using HarmonyLib;
using SI.Core;
using SI.Interop;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace Mymod.FM27;

// FM27's completion event has no path or success flag. Pair it with the
// submitted local target, FM's published path and an actual output write.
internal sealed record CareerSave(string Load, int Scene, string? PathBefore, long LengthBefore, long WrittenBefore,
    long? PublicationBefore, long StartedUtc, string? ExpectedName)
{
    private static CareerSave? _requested;
    private static float? _completedAt;
    private static bool _manualAttempt;
    private static long _completedUtc;
    private static readonly Regex RotationSuffix = new(@" \(v[0-9]{2,}\)$", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    private sealed record Stamp(string Path, long Bytes, long Written)
    {
        internal static Stamp Read(string path)
        {
            var file = new FileInfo(path);
            return new(file.FullName, file.Exists ? file.Length : -1, file.Exists ? file.LastWriteTimeUtc.Ticks : 0);
        }
    }
    private sealed record RollingSource(string Load, int Scene, Stamp Current, Stamp Main, long Published);
    private static RollingSource? _rolling;

    internal static void Install()
    {
        var harmony = new Harmony("local.mymod.fm27.careersave");
        try
        {
            harmony.PatchAll(typeof(Requested));
            harmony.PatchAll(typeof(Completed));
        }
        catch (Exception error)
        {
            harmony.UnpatchSelf();
            Plugin.Instance?.Log.LogWarning("Career save observation unavailable: " + error.Message);
        }
    }

    private static void ClearAttempt() { _requested = null; _completedAt = null; _manualAttempt = false; }
    internal static void Reset() { ClearAttempt(); _rolling = null; }

    internal static void Baseline(string load, string path, bool written = false)
    {
        if (!written && _rolling?.Load == load && string.Equals(path, _rolling.Current.Path, StringComparison.OrdinalIgnoreCase)) return;
        _rolling = null;
        try
        {
            var file = Stamp.Read(path);
            if (file.Bytes < 1 || !CareerLoad.IsWorld()) return;
            string stem = Path.GetFileNameWithoutExtension(path);
            string root = RotationSuffix.Replace(stem, "");
            var main = root == stem ? file : Stamp.Read(Path.Combine(Path.GetDirectoryName(path)!, root + ".fm"));
            _rolling = new(load, SceneManager.GetActiveScene().handle, file, main, CareerLoad.PublishedWrite);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException) { }
    }

    private static string? PublishedFile()
    {
        string? published;
        try { published = CareerLoad.ReadPublishedPath(); }
        catch (FileNotFoundException) { return null; }
        catch (DirectoryNotFoundException) { return null; }
        return published != null && Path.IsPathFullyQualified(published) &&
            string.Equals(Path.GetExtension(published), ".fm", StringComparison.OrdinalIgnoreCase) ? Path.GetFullPath(published) : null;
    }

    [HarmonyPatch(typeof(SaveGameHandlerModule), "DoSaveGame")]
    private static class Requested
    {
        private static void Prefix(Record? __0)
        {
            ClearAttempt();
            _manualAttempt = true;
            var plugin = Plugin.Instance;
            if (plugin == null || !CareerLoad.IsWorld()) return;
            try
            {
                long started = System.DateTime.UtcNow.Ticks;
                string? currentFile = plugin.CurrentLocalFile;
                string? path;
                string? expectedName = null;
                long? publication = null;
                string kind;
                if (__0 != null && __0.ContainsKey(0x6c67666e))
                {
                    string name = CareerLoad.Field(__0, 0x6c67666e), folder = CareerLoad.Field(__0, 0x6667666e);
                    string extension = CareerLoad.Field(__0, 0x434e714d);
                    if (string.IsNullOrWhiteSpace(name) || name != Path.GetFileName(name) || extension is not ("" or ".fm")) return;
                    expectedName = name + ".fm";
                    if (folder.Length == 0)
                    {
                        // FM's first-save dialog sends only the entered name.
                        // Take a baseline now; the completion must publish that exact file.
                        publication = CareerLoad.PublishedWrite;
                        path = PublishedFile();
                        kind = "named, awaiting published path";
                    }
                    else
                    {
                        if (!Path.IsPathFullyQualified(folder)) return;
                        path = Path.Combine(folder, expectedName);
                        kind = "named";
                    }
                }
                else if (currentFile is string current)
                {
                    // The menu/shortcut sends no name when saving the current game.
                    if (!string.Equals(current, PublishedFile(), StringComparison.OrdinalIgnoreCase)) return;
                    path = current;
                    kind = "current";
                }
                else
                {
                    // No bound source yet. The old preference is only a baseline:
                    // the published file must be written by this transaction.
                    publication = CareerLoad.PublishedWrite;
                    path = PublishedFile();
                    kind = "awaiting first published file";
                }
                string load = plugin.ObserveCurrentWorld();
                var file = path == null ? null : new FileInfo(path);
                _requested = new(load, SceneManager.GetActiveScene().handle, file?.FullName,
                    file?.Exists == true ? file.Length : -1, file?.LastWriteTimeUtc.Ticks ?? 0, publication, started, expectedName);
                plugin.Log.LogInfo($"FM save submitted ({kind})" + (publication == null ? ": " + path : ""));
            }
            catch (Exception error) { Plugin.Instance?.Log.LogWarning("Cannot read FM save target: " + error.Message); }
        }
    }

    [HarmonyPatch(typeof(SaveGameHandlerModule), "_Init_b__10_0")]
    private static class Completed
    {
        private static void Prefix(EventFromPlugin __0)
        {
            if (__0.ID == (uint)InteropEventIDs.EventForceUserToSave)
                Plugin.Instance?.ConfirmSaveWorld();
            if (__0.ID != (uint)InteropEventIDs.EventFmxSaveGameCompleted) return;
            // On this build ID 15 sends an empty System.Object; do not give a
            // different payload (for example an error record) the same meaning.
            try
            {
                if (__0.Value?.Get() != null || (_requested == null && (_manualAttempt || _rolling == null)))
                    ClearAttempt();
                else
                {
                    _completedAt = Time.unscaledTime;
                    _completedUtc = System.DateTime.UtcNow.Ticks;
                }
            }
            catch (Exception error) { ClearAttempt(); Plugin.Instance?.Log.LogWarning("Cannot confirm FM save: " + error.Message); }
        }
    }

    internal static void Tick(Plugin plugin)
    {
        if (_completedAt is not float completed) return;
        if (Time.unscaledTime - completed > 5) { ClearAttempt(); return; }
        try
        {
            if (_requested is not { } save)
            {
                ConfirmAutomatic(plugin);
                return;
            }
            if (save.Load != plugin.CurrentLoad || SceneManager.GetActiveScene().handle != save.Scene) { ClearAttempt(); return; }
            string? output = PublishedFile();
            if (output == null || save.ExpectedName != null &&
                !string.Equals(Path.GetFileName(output), save.ExpectedName, StringComparison.OrdinalIgnoreCase)) return;
            var file = new FileInfo(output);
            if (!file.Exists || file.Length == 0) return;
            bool samePath = string.Equals(output, save.PathBefore, StringComparison.OrdinalIgnoreCase);
            if (samePath)
            {
                if (file.Length == save.LengthBefore && file.LastWriteTimeUtc.Ticks == save.WrittenBefore) return;
                if (save.PublicationBefore != null && file.LastWriteTimeUtc.Ticks < save.StartedUtc) return;
            }
            else if (save.PublicationBefore is not long previous || previous == CareerLoad.PublishedWrite ||
                     file.CreationTimeUtc.Ticks < save.StartedUtc ||
                     file.LastWriteTimeUtc.Ticks < save.StartedUtc) return;
            ClearAttempt();
            plugin.SavedFileFromGame(save.Load, file);
        }
        catch (Exception error) when (error is IOException or System.Xml.XmlException or UnauthorizedAccessException)
        { /* FM can still be publishing the preferences immediately after ID 15. */ }
    }

    private static void ConfirmAutomatic(Plugin plugin)
    {
        if (!plugin.CareerReady || _rolling is not { } source || source.Load != plugin.CurrentLoad ||
            source.Scene != SceneManager.GetActiveScene().handle) { ClearAttempt(); return; }
        string? path = PublishedFile();
        if (path == null) return;
        bool current = string.Equals(path, source.Current.Path, StringComparison.OrdinalIgnoreCase);
        var prior = current ? source.Current : source.Main;
        if (!current && (!string.Equals(path, prior.Path, StringComparison.OrdinalIgnoreCase) ||
            source.Published == CareerLoad.PublishedWrite)) return;
        var file = new FileInfo(path);
        if (!file.Exists || file.Length == 0) return;
        long written = file.LastWriteTimeUtc.Ticks;
        if (prior.Bytes == file.Length && prior.Written == written ||
            Math.Abs(written - _completedUtc) > TimeSpan.FromSeconds(5).Ticks) return;
        ClearAttempt();
        plugin.SavedFileFromGame(source.Load, file, scanRotations: true);
    }
}
