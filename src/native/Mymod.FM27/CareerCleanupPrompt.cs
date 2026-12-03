using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UIElements;

namespace Mymod.FM27;

internal sealed class CareerCleanupPrompt
{
    private readonly List<(Button Button, Action Managed, Il2CppSystem.Action Native)> _buttons = new();
    private VisualElement? _overlay;
    private VisualElement? _disabledCard;
    private Label? _status;
    private Action<string>? _decide;
    private EventCallback<KeyDownEvent>? _keyDown;
    private EventCallback<WheelEvent>? _wheel;
    private EventCallback<ClickEvent>? _click;
    private bool _busy;

    public bool IsOpen => _overlay is not null;

    public void Open(VisualElement root, string label, int candidateCount, long bytes, Action<string> decide)
    {
        ArgumentNullException.ThrowIfNull(decide);
        Close();
        var overlay = new VisualElement { name = "mymod-career-cleanup", focusable = true };
        _overlay = overlay;
        _decide = decide;
        try
        {
            overlay.style.position = Position.Absolute;
            overlay.style.left = overlay.style.right = overlay.style.top = overlay.style.bottom = 0;
            overlay.style.alignItems = Align.Center;
            overlay.style.justifyContent = Justify.Center;
            overlay.style.backgroundColor = new Color(0.02f, 0.02f, 0.04f, 0.68f);
            var card = new VisualElement();
            card.style.width = 416;
            card.style.maxWidth = Length.Percent(94);
            card.style.paddingLeft = card.style.paddingRight = 20;
            card.style.paddingTop = card.style.paddingBottom = 16;
            card.style.backgroundColor = new Color(0.12f, 0.12f, 0.17f);
            var existingCard = root.Q<VisualElement>("mymod-portrait-settings");
            if (existingCard is not null)
                card.style.unityFontDefinition = existingCard.style.unityFontDefinition;
            else
            {
                int budget = 1600;
                FontDefinition? fallback = null;
                var font = PortraitSettingsPanel.FindGameFont(root, ref budget, ref fallback) ?? fallback;
                if (font is not null) card.style.unityFontDefinition = new StyleFontDefinition(font);
            }
            overlay.Add(card);
            Text(card, "是否清理这个生涯的照片？", 19);
            Text(card, label, 16);
            string size = bytes >= 1048576 ? $"{bytes / 1048576d:0.#} MiB" :
                bytes >= 1024 ? $"{bytes / 1024d:0.#} KiB" : $"{bytes} 字节";
            Text(card, $"{candidateCount} 张候选照片，共约 {size}", 14);
            Text(card, "登记的存档均未找到。如果只是移动或改名，请保留照片。", 14);
            Text(card, "清理本工具保存的照片、参考素材和游戏副本。主动导出的素材包保留。删除后无法撤销。", 13);
            _status = Text(card, "", 13);
            _status.style.display = DisplayStyle.None;

            var actions = new VisualElement();
            actions.style.flexDirection = FlexDirection.Row;
            actions.style.justifyContent = Justify.FlexEnd;
            actions.style.flexWrap = Wrap.Wrap;
            card.Add(actions);
            var keep = ButtonFor(actions, overlay, "保留照片", "keep");
            ButtonFor(actions, overlay, "清理照片", "delete").style.marginLeft = 8;
            _keyDown = (Action<KeyDownEvent>)(evt =>
            {
                if (evt.keyCode == KeyCode.Tab)
                {
                    evt.StopImmediatePropagation();
                    if (!_busy)
                    {
                        var next = overlay.focusController?.focusedElement?.Pointer == keep.Pointer
                            ? _buttons[1].Button : keep;
                        next.Focus();
                    }
                    return;
                }
                if (evt.keyCode != KeyCode.Escape) return;
                evt.StopImmediatePropagation();
                Submit(overlay, "keep");
            });
            _click = (Action<ClickEvent>)(evt => evt.StopPropagation());
            _wheel = (Action<WheelEvent>)(evt => evt.StopPropagation());
            overlay.RegisterCallback<KeyDownEvent>(_keyDown, TrickleDown.TrickleDown);
            overlay.RegisterCallback<ClickEvent>(_click);
            overlay.RegisterCallback<WheelEvent>(_wheel);
            root.Add(overlay);
            if (existingCard is not null && existingCard.enabledSelf)
            {
                _disabledCard = existingCard;
                existingCard.SetEnabled(false);
            }
            keep.Focus();
        }
        catch { Close(); throw; }
    }

    private static Label Text(VisualElement card, string value, int size)
    {
        var text = new Label(value) { pickingMode = PickingMode.Ignore, enableRichText = false };
        text.style.color = Color.white;
        text.style.fontSize = size;
        text.style.whiteSpace = WhiteSpace.Normal;
        text.style.marginBottom = 8;
        card.Add(text);
        return text;
    }

    private Button ButtonFor(VisualElement row, VisualElement owner, string text, string action)
    {
        Action handler = () => Submit(owner, action);
        var native = (Il2CppSystem.Action)handler;
        var button = new Button(native) { text = text };
        button.style.height = 34;
        button.style.paddingLeft = button.style.paddingRight = 12;
        button.style.color = Color.white;
        button.style.backgroundColor = new Color(0.23f, 0.23f, 0.29f);
        _buttons.Add((button, handler, native));
        row.Add(button);
        return button;
    }

    private void Submit(VisualElement owner, string action)
    {
        if (!ReferenceEquals(owner, _overlay) || _busy || _status is null) return;
        _busy = true;
        foreach (var item in _buttons) item.Button.SetEnabled(false);
        owner.Focus();
        _status.text = action == "keep" ? "正在保存选择…" : "正在清理照片…";
        _status.style.color = Color.white;
        _status.style.display = DisplayStyle.Flex;
        try { _decide!.Invoke(action); }
        catch (Exception error) { SetError(error.Message); }
    }

    public void SetError(string message)
    {
        if (_status is null) return;
        _busy = false;
        _status.text = "未能完成操作：" + message;
        _status.style.color = new Color(1f, 0.61f, 0.61f);
        _status.style.display = DisplayStyle.Flex;
        foreach (var item in _buttons) item.Button.SetEnabled(true);
    }

    public void Close()
    {
        var overlay = _overlay;
        _overlay = null;
        if (_keyDown is not null) overlay?.UnregisterCallback<KeyDownEvent>(_keyDown, TrickleDown.TrickleDown);
        if (_click is not null) overlay?.UnregisterCallback<ClickEvent>(_click);
        if (_wheel is not null) overlay?.UnregisterCallback<WheelEvent>(_wheel);
        _keyDown = null;
        _click = null;
        _wheel = null;
        foreach (var item in _buttons) item.Button.clickable = null;
        _buttons.Clear();
        if (overlay?.parent is not null) overlay.RemoveFromHierarchy();
        _disabledCard?.SetEnabled(true);
        _disabledCard = null;
        _status = null;
        _decide = null;
        _busy = false;
    }
}
