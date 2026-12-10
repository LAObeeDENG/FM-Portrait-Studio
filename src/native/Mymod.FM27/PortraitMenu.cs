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
        Il2CppSystem.Action Click, object Token, string? Career, string? Save, string? Snapshot);

    private MenuPage? _menuPage;
    private VisualElement? _actionFrame;
    private PortraitContributor? _contributor;

    private void InstallPortraitMenu()
    {
        try
        {
            ClassInjector.RegisterTypeInIl2Cpp<PortraitContributor>(new RegisterTypeOptions
                { Interfaces = new[] { typeof(IMenuContributor) } });
            _contributor = new PortraitContributor();
            var harmony = new Harmony("local.mymod.fm27.portraitmenu");
            harmony.PatchAll(typeof(OpenActions));
            try { harmony.PatchAll(typeof(AlignActionRow)); }
            catch (Exception error) { ReportMenuError(error); }
        }
        catch (Exception error) { _contributor = null; ReportMenuError(error); }
    }

    [HarmonyPatch(typeof(ContextMenuSubsystem), "OpenContextMenu", new[] { typeof(MenuContext) })]
    private static class OpenActions
    {
        // Let other mods register first without reordering FM's menu entries.
        [HarmonyPriority(Priority.Last)]
        private static void Prefix(MenuContext __0)
        {
            var plugin = Instance;
            if (plugin?._menuPage is not { } page || __0 == null) return;
            try
            {
                if (plugin.ActionFrame(__0.Target, page, opening: true) != null &&
                    plugin._contributor?.TryCast<IMenuContributor>() is { } contributor)
                    __0.AddContributor(contributor);
            }
            catch (Exception error) { plugin.ReportMenuError(error); }
        }
    }

    // FM may build or recycle a row well after opening the menu. Style only our own
    // bound label, before layout, without polling the panel or creating new text.
    [HarmonyPatch(typeof(CascadingMenu.EntryElement), "Bind",
        new[] { typeof(CascadingMenu), typeof(MenuDescription.EntryID) })]
    private static class AlignActionRow
    {
        private static void Postfix(CascadingMenu.EntryElement __instance)
        {
            var plugin = Instance;
            if (plugin?._portraitEntry is not { } entry) return;
            try
            {
                var id = __instance.Target;
                if (id.Index != entry.Id.Index || id.Version != entry.Id.Version ||
                    __instance.m_controller?.Description?.Pointer != entry.Menu.Pointer) return;
                foreach (var node in Elements(__instance))
                {
                    var label = node.TryCast<Label>();
                    if (label?.text != "生成头像") continue;
                    label.style.marginLeft = 0;
                    label.style.paddingLeft = 0;
                    return;
                }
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

    private bool UpdatePortraitMenu(VisualElement root, VisualElement header, string? name, string? id)
    {
        try
        {
            var page = _menuPage;
            if (page != null && page.Root.Pointer == root.Pointer && page.Scope.Pointer == header.Pointer &&
                page.Name == name && page.Id == id && page.Load == _loadId)
            {
                var frame = _portraitEntry?.Frame ?? _actionFrame;
                if (frame != null && Shown(frame) && (header.Contains(frame) ||
                    (_portraitEntry != null && ActionFrame(frame, page) != null)))
                {
                    if (_button != null) DetachButton();
                    return true;
                }
                if (_portraitEntry == null) return false;
            }
            ResetPortraitMenu();
            if (_loadId == null || string.IsNullOrWhiteSpace(name) || string.IsNullOrWhiteSpace(id)) return false;
            _menuPage = new MenuPage(root, header, name, id, _loadId);
            // FM populates Actions lazily. Avoid showing a second button before the first click.
            if (_contributor == null) return false;
            foreach (var node in Elements(header))
            {
                if (!IsActions(node)) continue;
                _actionFrame = node;
                if (!Shown(node)) continue;
                DetachButton();
                return true;
            }
        }
        catch (Exception error) { ResetPortraitMenu(); ReportMenuError(error); }
        return false;
    }

    private static bool Shown(VisualElement node) =>
        node.visible && node.worldBound.width > 0 && node.worldBound.height > 0;

    private static bool IsActions(VisualElement node) =>
        node.name?.Contains("FrameActions", StringComparison.OrdinalIgnoreCase) == true;

    private VisualElement? ActionFrame(VisualElement? target, MenuPage page, bool opening = false)
    {
        VisualElement? frame = null;
        for (var node = target; node != null; node = node.parent)
        {
            if (node.Pointer == page.Scope.Pointer) return frame;
            if (node.name == "PlayerReport")
            {
                if (frame?.name != "FrameActions" || !Shown(frame)) return null;
                var report = page.Scope.parent;
                while (report != null && report.name != "PlayerReport") report = report.parent;
                if (report?.Pointer != node.Pointer) return null;
                // A visible placeholder can survive a skin switch. Never attach to an
                // unverified toolbar, but let the verified header show its own button.
                if (frame.parent is { name: "PlayerReportHeaderRemapper" } binding &&
                    Shown(binding) && BoundId(binding) == page.Id) return frame;
                if (opening)
                {
                    _actionFrame = null;
                    RemovePortraitEntry();
                }
                return null;
            }
            if (IsActions(node)) frame = node;
        }
        return null;
    }

    private bool MenuPageCurrent(MenuPage page) =>
        ReferenceEquals(page, _menuPage) && page.Load == _loadId &&
        IsCurrentPortraitPage(page.Root, page.Scope, page.Name, page.Id);

    private void PopulatePortrait(MenuPage page, MenuContext context, MenuDescription.EntryID parent)
    {
        try
        {
            if (!ReferenceEquals(page, _menuPage) || context == null ||
                context.Description is not { } menu) return;
            var previous = _portraitEntry;
            bool reused = previous?.Menu.Pointer == menu.Pointer;
            if (ActionFrame(context.Target, page) is not { } frame || !MenuPageCurrent(page))
            {
                if (reused) RemovePortraitEntry();
                return;
            }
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
                        ActionFrame(frame, page) != null) OpenCurrent();
                }
                catch (Exception error) { ReportMenuError(error); }
            });
            var item = menu.AddItem(parent, "生成头像", click);
            // Opening a panel is safe before binding. PollBackend still requires an active save.
            var entry = new PortraitEntry(frame, menu, item, click, token, _careerId, _activeSave, _snapshotId);
            if (!OwnsEntry(entry)) { _actionFrame = null; return; }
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
        _actionFrame = null;
        try { RemovePortraitEntry(); }
        catch (Exception error) { ReportMenuError(error); }
    }

    private void ReportMenuError(Exception error)
    {
        _actionFrame = null;
        if (_menuErrorReported) return;
        _menuErrorReported = true;
        Log.LogWarning("Portrait actions menu: " + error.Message);
    }
}
