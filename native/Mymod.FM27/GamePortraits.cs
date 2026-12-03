// FM27.1 graphics indexing and panel reload based on Rob Macrae's RegenerateFM
// (6a0a4f57, GPL-3.0-or-later). Only directories holding the changed project pictures are rescanned.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using System.Xml.Linq;
using SI.Bindable;
using SI.Core;
using UnityEngine;
using DateTime = System.DateTime;

namespace Mymod.FM27;

internal sealed class GamePortraits
{
    internal sealed record Target(string PlayerId, bool Active);
    internal sealed record RefreshResult(bool Succeeded, string Message);
    private readonly ResourcesSubsystem _resources;
    private readonly Dictionary<string, Target> _folders = new(StringComparer.OrdinalIgnoreCase);
    private readonly Dictionary<IntPtr, (ResourcesSubsystem.LocalPathRegistration Path, int Before)> _scans = new();
    private readonly HashSet<string> _registering = new(StringComparer.OrdinalIgnoreCase);
    private readonly DateTime _deadline = DateTime.UtcNow.AddMinutes(2);
    private DateTime? _refillAfter;
    private bool _started;
    private readonly bool _reloadPanels;

    internal GamePortraits(Target[] targets, bool reloadPanels = true)
    {
        _reloadPanels = reloadPanels;
        string pack = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments),
            "Sports Interactive", "Football Manager 27", "graphics", "MymodPortraits");
        foreach (var target in targets)
        {
            if (!Regex.IsMatch(target.PlayerId, @"\A(?:r-)?[1-9][0-9]{0,18}\z"))
                throw new ArgumentException("头像映射 ID 格式无法识别。");
            string folder = Path.Combine(pack, target.PlayerId);
            if (target.Active)
            {
                var mapping = XElement.Load(Path.Combine(folder, "config.xml")).Element("list")?.Element("record");
                string? stem = (string?)mapping?.Attribute("from");
                if (stem == null || !Regex.IsMatch(stem, @"\Aportrait(?:-[0-9a-f]{16})?\z") ||
                    (string?)mapping?.Attribute("to") != $"graphics/pictures/person/{target.PlayerId}/portrait" ||
                    !File.Exists(Path.Combine(folder, stem + ".png")))
                    throw new IOException("FM 用户目录中的头像或配置未匹配此球员。");
            }
            else if (!Directory.Exists(folder) || Directory.EnumerateFileSystemEntries(folder).Any())
                throw new IOException("应停用的项目头像目录没有清空。");
            _folders.Add(folder, target);
        }
        var systems = Resources.FindObjectsOfTypeAll<ResourcesSubsystem>();
        if (systems.Length != 1) throw new InvalidOperationException("无法确定 FM 的图像资源管理器。");
        _resources = systems[0];
    }

    internal RefreshResult? Tick()
    {
        try
        {
            if (DateTime.UtcNow >= _deadline) return new(false, "FM 头像资源刷新超时。");
            if (_refillAfter.HasValue)
            {
                if (DateTime.UtcNow < _refillAfter.Value) return null;
                var root = Plugin.Instance?.Root();
                if (root == null) return null;
                // ReloadPanels can leave an expanded attributes section with zero-width children.
                foreach (var element in Plugin.Elements(root).ToArray())
                {
                    if (element.GetIl2CppType().Name != "ExpandableContentElement" || element.worldBound.width <= 0 ||
                        element.hierarchy.childCount == 0) continue;
                    bool hidden = true;
                    for (int i = 0; i < element.hierarchy.childCount && hidden; ++i)
                        hidden = element.hierarchy.ElementAt(i).worldBound.width <= 0;
                    if (hidden) element.Cast<ExpandableContentElement>().RefreshVisibleElements();
                }
                return new(true, "FM 已扫描头像并刷新资料页。");
            }

            if (!_started)
            {
                var paths = _resources.m_localPaths;
                var found = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                var existing = new List<ResourcesSubsystem.LocalPathRegistration>();
                for (int i = 0; i < paths.Count; i++)
                {
                    var registration = paths[i];
                    if (registration == null || string.IsNullOrEmpty(registration.Path)) continue;
                    string dir = Path.TrimEndingDirectorySeparator(Path.GetFullPath(registration.Path));
                    if (_folders.ContainsKey(dir)) found.Add(dir);
                    else
                    {
                        if (!_folders.Keys.Any(f => f.StartsWith(dir + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))) continue;
                        if (registration.IsScanning) return null;
                        if (!IndexesOurPicture(registration)) continue;
                    }
                    if (registration.IsScanning) return null;
                    existing.Add(registration);
                }
                foreach (var registration in existing)
                {
                    int before = registration.ScanGeneration;
                    _resources.StartLocalPathScan(registration);
                    _scans.Add(registration.Pointer, (registration, before));
                }
                foreach (var folder in _folders.Keys.Where(f => !found.Contains(f)))
                {
                    _resources.RegisterLocalPath(folder, null);
                    _registering.Add(folder);
                }
                _started = true;
                return null;
            }

            if (_registering.Count > 0)
            {
                foreach (var registration in _resources.m_localPaths)
                    if (registration?.Path != null && _registering.Remove(Path.TrimEndingDirectorySeparator(Path.GetFullPath(registration.Path))))
                        _scans.Add(registration.Pointer, (registration, -1));
                if (_registering.Count > 0) return null;
            }
            foreach (var scan in _scans.Values)
            {
                var registration = scan.Path;
                if (registration.IsScanning || registration.ScanGeneration <= scan.Before || registration.Index == null) return null;
                string folder = Path.TrimEndingDirectorySeparator(Path.GetFullPath(registration.Path));
                if (_folders.TryGetValue(folder, out var target))
                {
                    if ((registration.Index.FileCount > 0) != target.Active)
                        return new(false, $"FM 对 {target.PlayerId} 的扫描结果与当前生涯头像设置不一致。");
                }
                else if (_folders.Values.Any(t => !t.Active) && IndexesOurPicture(registration, inactiveOnly: true))
                    return new(false, "FM 仍有停用生涯的项目头像索引。");
            }
            if (!_reloadPanels) return new(true, "已清除停用的项目头像索引。");
            var panels = Resources.FindObjectsOfTypeAll<PanelManager>();
            if (panels.Length != 1) return new(false, "无法确定 FM 当前资料页面板。");
            panels[0].ReloadPanels();
            _refillAfter = DateTime.UtcNow.AddSeconds(0.5);
            return null;
        }
        catch (Exception error) { return new(false, "FM 头像资源刷新失败：" + error.Message); }
    }

    // FM also indexes the graphics root at startup. Only rescan an ancestor if
    // its own index contains a physical image from one of the changed UID directories.
    private bool IndexesOurPicture(ResourcesSubsystem.LocalPathRegistration registration, bool inactiveOnly = false)
    {
        var index = registration.Index;
        if (index == null || index.FileCount == 0) return false;
        foreach (var entry in index.m_filesByKey)
            foreach (string file in entry.Value)
            {
                if (!file.Contains("MymodPortraits", StringComparison.OrdinalIgnoreCase) &&
                    !registration.Path.EndsWith("MymodPortraits", StringComparison.OrdinalIgnoreCase)) continue;
                string path = file;
                if (Uri.TryCreate(file, UriKind.Absolute, out var uri) && uri.IsFile) path = uri.LocalPath;
                string? folder = Path.GetDirectoryName(Path.GetFullPath(path, registration.Path));
                if (folder != null && _folders.TryGetValue(folder, out var target) && (!inactiveOnly || !target.Active))
                {
                    Plugin.Instance?.Log.LogInfo($"FM index contains project portrait {target.PlayerId}: {entry.Key}");
                    return true;
                }
            }
        return false;
    }
}
