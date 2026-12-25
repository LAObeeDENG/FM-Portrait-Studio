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
    internal VisualElement? IdControl { get; private init; }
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
        VisualElement? menuBinding = null;
        string? menuId = null;
        // FM can put the report header outside the topmost content panel.
        if (header != null && panel != null && !panel.Contains(header))
        {
            if (Unique(header, "PersonPicture", out multiple) == null)
            {
                // A skin may hide just the portrait or move the entire player banner.
                if (multiple || Unique(header, "PlayerReportHeaderRemapper", out _) is not {} binding ||
                    Plugin.BoundId(binding) is not string idValue) return null;
                var report = Ancestor(header, "PlayerReport");
                if (report == null) return null;
                var moved = Unique(report, "MovedPlayerReportHeader", out multiple);
                if (multiple) return null;
                menuHeader = header;
                menuBinding = binding;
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
            page = new PlayerPage(scope, header, (name, id)) { IdControl = anchors.Id };
        }
        page ??= Read(scope, header, menuHeader != null);
        if (menuHeader != null)
        {
            if (page == null || page.Identity.Id != menuId || string.IsNullOrWhiteSpace(page.Identity.Name)) return null;
            return header == menuHeader ? page : page with { MenuHeader = menuHeader, IdControl = menuBinding };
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
                idControl ??= item;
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
        if (id == null && nameControl != null)
        {
            id = Plugin.VisibleId(header);
            if (HeaderPortrait(header) is {} image &&
                PlayerId.FromNewgen(image.m_imageAddressableID) is string resourceId)
            {
                if (id != null && id != resourceId) return null;
                // A replacement photo still belongs to this resource, even if FM
                // no longer has a 3D texture or appearance description in cache.
                if (id == null && OriginalPortrait.Displayed(image) &&
                    (image.sprite != null ? image.sprite.name != "none" && image.sprite.texture != null : image.image != null))
                    id = resourceId;
            }
        }
        return new PlayerPage(scope, header, (name, id)) { IdControl = idControl };
    }

    internal static SI.UI.Image? HeaderPortrait(VisualElement header) =>
        Unique(header, "PersonPicture", out _) is {} picture
            ? Unique(picture, "PersonImage", out _)?.TryCast<SI.UI.Image>() : null;

    private static IReadOnlyNode? PanelPerson(GamePanel panel)
    {
        var key = panel.Key;
        if (!key.IsValid() || !GameSubsystems.TryGet<Bindings>(out var bindings) || bindings == null ||
            !bindings.TryGetNode(ref key, out var scope) || scope == null) return null;
        var person = Child(scope, "person");
        if (person == null) return null;
        var alias = person.Alias;
        if (!alias.IsValid()) return person;
        return bindings.TryGetNode(ref alias, out var target) ? target : null;
    }

    // FM uses the same silhouette for many players. Resolve objectID back to
    // the header's actual Person.UniqueId before accepting that shared image.
    internal TypedValue? BoundPerson(string id)
    {
        if (IdControl?.TryCast<IBindableComponent>()?.GetView() is not {} view ||
            !GameSubsystems.TryGet<Bindings>(out var bindings) || bindings == null) return null;
        var key = view.Key;
        if (!bindings.TryGetNode(ref key, out var scope) || scope == null ||
            Child(scope, "objectID") is not {} objectId) return null;
        var uid = PersonUid(bindings, objectId);
        return uid != null && PlayerId.Parse(uid.Value?.AsString()) == id ? uid.Parent?.Value : null;
    }

    internal static IReadOnlyNode? PersonUid(Bindings bindings, IReadOnlyNode objectId)
    {
        var source = BindingUtils.ResolveAliasSource(bindings, objectId.Key);
        if (!source.IsValid() || !bindings.TryGetNode(ref source, out var uid) || uid == null ||
            !string.Equals(uid.Name, "UniqueId", StringComparison.OrdinalIgnoreCase)) return null;
        var person = uid.Parent?.Value;
        return person != null && !person.IsNull && person.DataType?.FullName == typeof(FM.UI.PersonReference).FullName
            ? uid : null;
    }

    internal PortraitSelection<SI.UI.Image> FindPortrait(string id)
    {
        PortraitSelection<SI.UI.Image> result = default;
        if (Identity.Id != id) return result;
        string person = "person_" + id, newgen = "newgen_" + id;
        void Scan(VisualElement scope)
        {
            foreach (var element in Plugin.Elements(scope))
            {
                if (element.TryCast<SI.UI.Image>() is not {} image) continue;
                var address = image.m_imageAddressableID;
                if (address == newgen) result.AddNewgen(OriginalPortrait.Displayed(image) ? image : null);
                else if (address == person && OriginalPortrait.Displayed(image)) result.AddStock(image);
            }
        }

        // Grok may show the same portrait twice. Prefer the report's dedicated
        // photo card only when it contains this player's visible newgen resource.
        var report = Ancestor(Header, "PlayerReport");
        if (report != null && Unique(report, "WhiteSkin-PhotoCardPicture", out _) is {} card)
        {
            Scan(card);
            if (result.MappingImage?.m_imageAddressableID == newgen) return result;
        }
        Scan(Scope);
        if (result.NeedsLookup && ExtraPortraitScope(id, report) is {} extra) Scan(extra);
        return result;
    }

    private static VisualElement? Ancestor(VisualElement element, string name)
    {
        for (var node = element.parent; node != null; node = node.parent)
            if (node.name == name) return node;
        return null;
    }

    // Only use the age next to a portrait already matched to this player.
    internal static VisualElement? PhotoAgeBox(VisualElement image) =>
        Ancestor(image, "WhiteSkin-PhotoColumn") is {} column
            ? Unique(column, "WhiteSkin-PersonalAgeBox", out _) : null;

    private VisualElement? ExtraPortraitScope(string id, VisualElement? report)
    {
        // Resolve only sets a separate menu header after matching both player IDs.
        if (MenuHeader.Pointer != Header.Pointer)
            return Scope.Contains(MenuHeader) || MenuHeader.Contains(Scope) ? null : MenuHeader;
        if (Scope.Pointer != Header.Pointer || report == null) return null;
        VisualElement? extra = null;
        foreach (var node in report.Query<VisualElement>("PlayerReportHeaderRemapper", (string?)null).ToList())
        {
            if (!Shown(node) || Header.Contains(node) || node.Contains(Header) || Plugin.BoundId(node) != id) continue;
            if (extra != null) return null;
            extra = node;
        }
        return extra;
    }

    internal (bool Newgen, string Evidence)? PortraitTarget(string id, SI.UI.Image? image)
    {
        if (Identity.Id != id) return null;
        const string source = "SI.UI.Image.m_imageAddressableID=";
        var address = image?.m_imageAddressableID;
        if (AppearanceValues.CurrentResource(id, address)) return (true, source + address);
        if (address == "person_" + id) return (false, source + address);
        if (HeaderPortrait(Header) is not {} portrait ||
            portrait.m_imageAddressableID != "person_default" || portrait.sprite?.name != "none" ||
            BoundPerson(id) == null) return null;
        return (false, $"Person.UniqueId={id};PersonPicture.PersonImage=person_default");
    }

    // Only inspect already materialised person fields. Never subscribe, retain a game
    // object, or use an unverified panel binding to supply a missing header identity.
    private static void Observe(GamePanel panel, PlayerPage page)
    {
        try
        {
            var person = PanelPerson(panel);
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
