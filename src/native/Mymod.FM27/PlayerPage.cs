using System;
using Il2CppInterop.Runtime;
using SI.Bindable;
using SI.Core;
using SI.UI;
using UnityEngine.UIElements;
using GamePanel = SI.Bindable.Panel;

namespace Mymod.FM27;

// A snapshot for one synchronous UI operation. Resolve again after any await or navigation.
internal sealed record PlayerPage(VisualElement Scope, VisualElement Header, (string? Name, string? Id) Identity)
{
    internal VisualElement MenuHeader { get; init; } = Header;
    // The idle poll may reuse control locations briefly, never their contents.
    // An action or a completed backend task always performs the full ambiguity check.
    private sealed record Anchors(VisualElement Name, VisualElement Id, VisualElement Marker, long Until);
    private static Anchors? _anchors;
    private static (IntPtr Header, ulong Key, string? Name, string? Id)? _observed;

    internal static void Reset()
    {
        _anchors = null;
        _observed = null;
    }

    internal static PlayerPage? Resolve(VisualElement? root, bool polling = false)
    {
        var anchors = _anchors;
        var previous = _observed;
        Reset();
        if (root == null) return null;
        var panel = PanelManager.Instance?.GetOpenPanelInHighestLayer();
        var header = Unique(root, "ReportHeader", out bool multiple);
        if (multiple) return null;
        VisualElement? menuHeader = null;
        string? menuId = null;
        // FM can put the report header outside the topmost content panel.
        if (header != null && panel != null && !panel.Contains(header))
        {
            if (Unique(header, "PersonPicture", out multiple) == null)
            {
                // A skin may hide just the portrait or move the entire player banner.
                if (multiple || Unique(header, "PlayerReportHeaderRemapper", out _) is not {} binding ||
                    Plugin.BoundId(binding) is not string idValue) return null;
                var report = header.parent;
                while (report != null && report.name != "PlayerReport") report = report.parent;
                if (report == null) return null;
                var moved = Unique(report, "MovedPlayerReportHeader", out multiple);
                if (multiple) return null;
                menuHeader = header;
                menuId = idValue;
                header = moved ?? header;
            }
            panel = null;
        }
        if (panel != null && (panel.CurrentState != GamePanel.State.Active || !root.Contains(panel))) return null;
        // A redesigned report may retain the dedicated player banner but omit its wrapper.
        if (header == null && panel != null)
            header = Unique(panel, "report-player-banner-max", out _);
        if (header == null) return null;
        VisualElement scope = panel ?? header;
        PlayerPage? page = null;
        if (polling && anchors != null && Environment.TickCount64 < anchors.Until &&
            header.Contains(anchors.Name) && header.Contains(anchors.Id) &&
            scope.Contains(anchors.Marker) && Shown(anchors.Marker) &&
            anchors.Name.visible && anchors.Id.visible &&
            Plugin.BoundName(anchors.Name) is string name && Plugin.BoundId(anchors.Id) is string id)
        {
            _anchors = anchors;
            page = new PlayerPage(scope, header, (name, id));
        }
        page ??= Read(scope, header, menuHeader != null);
        if (menuHeader != null)
        {
            if (page == null || page.Identity.Id != menuId || string.IsNullOrWhiteSpace(page.Identity.Name)) return null;
            return header == menuHeader ? page : page with { MenuHeader = menuHeader };
        }
        if (panel != null && page != null)
        {
            _observed = (header.Pointer, panel.Key.m_key, page.Identity.Name, page.Identity.Id);
            if (_observed != previous) Observe(panel, page);
        }
        return page;
    }

    // Native name query keeps the traversal in UI Toolkit, including when no report is open.
    private static VisualElement? Unique(VisualElement scope, string name, out bool multiple)
    {
        multiple = false;
        VisualElement? result = null;
        foreach (var item in scope.Query<VisualElement>(name, (string?)null).ToList())
        {
            if (!Shown(item)) continue;
            if (result != null) { multiple = true; return null; }
            result = item;
        }
        return result;
    }

    private static bool Shown(VisualElement item) =>
        item.visible && item.worldBound.width > 0 && item.worldBound.height > 0;

    private static PlayerPage? Read(VisualElement scope, VisualElement header, bool requireBinding)
    {
        string? name = null, id = null;
        VisualElement? nameControl = null, idControl = null, marker = null;
        foreach (var item in Plugin.Elements(header))
        {
            if (!item.visible) continue;
            if (Plugin.BoundName(item) is string label)
            {
                if (name != null && name != label) return null;
                name = label;
                nameControl = item;
            }
            if (Plugin.BoundId(item) is string value)
            {
                if (id != null && id != value) return null;
                id = value;
                idControl = item;
            }
            if (marker != null || !Shown(item)) continue;
            if (item.name == "report-player-banner-max") marker = item;
            else if (item.TryCast<SIText>() is { } text)
            {
                var binding = text.m_textBinding;
                if (binding.Kind == BindingMethodKind.Direct &&
                    binding.Direct?.Path.ToString() is "person.PositionCombinedString" or "person.PositionCombinedStringLong")
                    marker = item;
            }
        }
        marker ??= Unique(scope, "PlayerAttributesBlock", out _);
        if (marker == null || (requireBinding && idControl == null)) return null;
        if (nameControl != null && idControl != null)
            _anchors = new Anchors(nameControl, idControl, marker, Environment.TickCount64 + 2000);
        return new PlayerPage(scope, header, (name, id ?? Plugin.VisibleId(header)));
    }

    // Only inspect already materialised person fields. Never subscribe, retain a game
    // object, or use an unverified panel binding to supply a missing header identity.
    private static void Observe(GamePanel panel, PlayerPage page)
    {
        try
        {
            var key = panel.Key;
            if (!key.IsValid() || !GameSubsystems.TryGet<Bindings>(out var bindings) || bindings == null ||
                !bindings.TryGetNode(ref key, out var scope) || scope == null) return;
            var person = Child(scope, "person");
            if (person != null)
            {
                var alias = person.Alias;
                if (alias.IsValid() && bindings.TryGetNode(ref alias, out var target)) person = target;
            }
            string? type = person?.Value?.DataType?.FullName;
            string? id = null, name = null;
            if (person != null && type == typeof(FM.UI.PersonReference).FullName)
            {
                id = Field(person, "UniqueId");
                name = Field(person, "Name");
            }
            string observation = $"panel={panel.PanelID?.ID} person={type ?? "unknown"} " +
                $"id={Compare(id, page.Identity.Id)} name={Compare(name, page.Identity.Name)}";
            Plugin.Instance?.Log.LogInfo("Profile binding comparison: " + observation);
        }
        catch (Exception error)
        {
            Plugin.Instance?.Log.LogDebug("Profile binding unavailable: " + error.GetType().Name);
        }
    }

    private static string Compare(string? value, string? expected) =>
        string.IsNullOrWhiteSpace(value) ? "missing" : string.IsNullOrWhiteSpace(expected) ? "unpaired" :
        value == expected ? "match" : "different";

    private static IReadOnlyNode? Child(IReadOnlyNode parent, string name)
    {
        IReadOnlyNode? found = null;
        for (var node = parent.FirstChild; node != null; node = node.NextSibling)
        {
            if (!string.Equals(node.Name, name, StringComparison.OrdinalIgnoreCase)) continue;
            if (found != null) return null;
            found = node;
        }
        return found;
    }

    private static string? Field(IReadOnlyNode person, string name)
    {
        var value = Child(person, name)?.Value;
        return value == null || value.IsNull ? null : value.AsString();
    }
}
