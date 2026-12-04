// Actions menu contributor and FrameActions ancestry check adapted from RegenerateFM 6a0a4f57 (GPL-3.0-or-later).
using System;
using HarmonyLib;
using Il2CppInterop.Runtime.Injection;
using SI.UI;
using UnityEngine.UIElements;

namespace Mymod.FM27;

public sealed partial class Plugin
{
    private sealed record MenuPage(VisualElement Root, VisualElement Scope, string Name, string Id, string Load);
    private sealed record PortraitEntry(VisualElement Frame, MenuDescription Menu, MenuDescription.EntryID Id,
        Il2CppSystem.Action Click, object Token, string Career, string Save, string Snapshot);

    private MenuPage? _menuPage;
    private PortraitContributor? _contributor;

    private void InstallPortraitMenu()
    {
        try
        {
            ClassInjector.RegisterTypeInIl2Cpp<PortraitContributor>(new RegisterTypeOptions
                { Interfaces = new[] { typeof(IMenuContributor) } });
            _contributor = new PortraitContributor();
            new Harmony("local.mymod.fm27.portraitmenu").PatchAll(typeof(OpenActions));
        }
        catch (Exception error) { ReportMenuError(error); }
    }

    [HarmonyPatch(typeof(ContextMenuSubsystem), "OpenContextMenu", new[] { typeof(MenuContext) })]
    private static class OpenActions
    {
        private static void Prefix(MenuContext __0)
        {
            var plugin = Instance;
            if (plugin?._menuPage is not { } page || __0 == null) return;
            try
            {
                if (ActionFrame(__0.Target, page.Scope) != null &&
                    plugin._contributor?.TryCast<IMenuContributor>() is { } contributor)
                    __0.AddContributor(contributor);
            }
            catch (Exception error) { plugin.ReportMenuError(error); }
        }
    }

    public sealed class PortraitContributor : Il2CppSystem.Object
    {
        public PortraitContributor(IntPtr pointer) : base(pointer) { }
        public PortraitContributor() : base(ClassInjector.DerivedConstructorPointer<PortraitContributor>())
            => ClassInjector.DerivedConstructorBody(this);

        public bool IsBoundToMenu { get; private set; }
        public void BindToMenu(ref MenuContext context, MenuDescription.EntryID parent)
        {
            if (Instance?._menuPage is not { } page) return;
            Instance.PopulatePortrait(page, context, parent);
            IsBoundToMenu = true;
        }
        public void UnbindFromMenu() => IsBoundToMenu = false;
    }
    private PortraitEntry? _portraitEntry;
    private bool _menuErrorReported;
    private int _alignmentChecks;

    // The built-in SIText rows have no inset. Unity Label adds both margin and padding.
    private static bool AlignPortraitAction(VisualElement header, PortraitEntry entry)
    {
        var root = header.panel?.visualTree;
        if (root == null) return false;
        foreach (var content in root.Query<VisualElement>("ContentBaseElement", (string?)null).ToList())
        {
            var row = content.parent?.TryCast<CascadingMenu.EntryElement>();
            if (row?.m_controller?.Description?.Pointer != entry.Menu.Pointer ||
                row.Target.Index != entry.Id.Index || row.Target.Version != entry.Id.Version) continue;
            foreach (var node in Elements(content))
            {
                var label = node.TryCast<Label>();
                if (label?.text != "生成头像" || label.worldBound.width <= 0) continue;
                label.style.marginLeft = 0;
                label.style.paddingLeft = 0;
                return true;
            }
        }
        return false;
    }

    private bool UpdatePortraitMenu(VisualElement root, VisualElement header, string? name, string? id)
    {
        try
        {
            var page = _menuPage;
            if (page != null && page.Root.Pointer == root.Pointer && page.Scope.Pointer == header.Pointer &&
                page.Name == name && page.Id == id && page.Load == _loadId)
            {
                if (_portraitEntry is not { } entry) return false;
                if (_alignmentChecks > 0)
                {
                    _alignmentChecks--;
                    if (AlignPortraitAction(header, entry)) _alignmentChecks = 0;
                }
                if (entry.Frame.visible && entry.Frame.worldBound.width > 0 && entry.Frame.worldBound.height > 0 &&
                    ActionFrame(entry.Frame, header) != null) return true;
            }
            ResetPortraitMenu();
            if (_loadId == null || string.IsNullOrWhiteSpace(name) || string.IsNullOrWhiteSpace(id)) return false;
            _menuPage = new MenuPage(root, header, name, id, _loadId);
        }
        catch (Exception error) { ResetPortraitMenu(); ReportMenuError(error); }
        return false;
    }

    private static VisualElement? ActionFrame(VisualElement? target, VisualElement scope)
    {
        VisualElement? frame = null;
        for (var node = target; node != null; node = node.parent)
        {
            if (node.Pointer == scope.Pointer) return frame;
            if (node.name?.Contains("FrameActions", StringComparison.OrdinalIgnoreCase) == true) frame = node;
        }
        return null;
    }

    private bool MenuPageCurrent(MenuPage page) =>
        ReferenceEquals(page, _menuPage) && page.Load == _loadId && CareerReady &&
        IsCurrentPortraitPage(page.Root, page.Scope, page.Name, page.Id);

    private void PopulatePortrait(MenuPage page, MenuContext context, MenuDescription.EntryID parent)
    {
        try
        {
            if (!ReferenceEquals(page, _menuPage) || context == null ||
                context.Description is not { } menu) return;
            var previous = _portraitEntry;
            bool reused = previous?.Menu.Pointer == menu.Pointer;
            if (ActionFrame(context.Target, page.Scope) is not { } frame || !MenuPageCurrent(page) ||
                _careerId is not { } career || _activeSave is not { } save || _snapshotId is not { } snapshot)
            {
                if (reused) RemovePortraitEntry();
                return;
            }
            // First open can populate the visible rows after the menu event.
            _alignmentChecks = 3;
            if (reused && previous != null && previous.Frame.Pointer == frame.Pointer &&
                EntryCurrent(previous) && OwnsEntry(previous)) return;
            RemovePortraitEntry();
            // A retired native delegate must not retain its own description or open a newer page.
            var token = new object();
            var click = (Il2CppSystem.Action)(Action)(() =>
            {
                try
                {
                    if (_portraitEntry is { } current && current.Token == token &&
                        EntryCurrent(current) && MenuPageCurrent(page) &&
                        ActionFrame(frame, page.Scope) != null) OpenCurrent();
                }
                catch (Exception error) { ReportMenuError(error); }
            });
            var item = menu.AddItem(parent, "生成头像", click);
            var entry = new PortraitEntry(frame, menu, item, click, token, career, save, snapshot);
            if (!OwnsEntry(entry)) return;
            _portraitEntry = entry;
            DetachButton();
            if (previous == null) Evidence("portrait_action_added", page.Name, page.Id);
        }
        catch (Exception error) { ReportMenuError(error); }
    }

    private bool EntryCurrent(PortraitEntry entry) =>
        entry.Career == _careerId && entry.Save == _activeSave && entry.Snapshot == _snapshotId;

    // FM can clear and recycle a description. Never remove someone else's replacement.
    private static bool OwnsEntry(PortraitEntry entry) => entry.Menu.HasEntry(entry.Id) &&
        entry.Menu.GetEntry(entry.Id)?.HandleInteraction?.Pointer == entry.Click.Pointer;

    private void RemovePortraitEntry()
    {
        var previous = _portraitEntry;
        _portraitEntry = null;
        if (previous != null && OwnsEntry(previous)) previous.Menu.Remove(previous.Id);
    }

    private void ResetPortraitMenu()
    {
        _menuPage = null;
        try { RemovePortraitEntry(); }
        catch (Exception error) { ReportMenuError(error); }
    }

    private void ReportMenuError(Exception error)
    {
        if (_menuErrorReported) return;
        _menuErrorReported = true;
        Log.LogWarning("Portrait actions menu: " + error.Message);
    }
}
