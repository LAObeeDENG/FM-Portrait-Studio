using System;
using System.Collections.Generic;
using System.Linq;
using Il2CppInterop.Runtime;
using UnityEngine;
using UnityEngine.UIElements;

namespace Mymod.FM27;

internal sealed record PanelCandidate(string Id, string Style, bool AppliedToGame, bool ProjectAccepted);
internal sealed record PanelGenerationModel(string Id, string Label, bool Credential, bool Adapter, bool Ready,
    bool TextToImage, int ReferenceLimit, bool VerifiedText, int[] VerifiedReferenceCounts)
{
    internal string Configuration => ReferenceLimit == 0 ? "配置仅文字" :
        (TextToImage ? "配置参考上限" : "配置仅参考，上限") + $" {ReferenceLimit} 张";

    internal string OutputHistory()
    {
        int total = VerifiedReferenceCounts.Length + (VerifiedText ? 1 : 0);
        if (total == 0) return "暂无验证记录";
        var modes = new List<string>(3);
        if (VerifiedText) modes.Add("纯文字");
        foreach (int count in VerifiedReferenceCounts.Take(3 - modes.Count))
            modes.Add(count switch { 1 => "单参考", 2 => "双参考", _ => $"{count} 张参考" });
        return "曾出图：" + string.Join("、", modes) + (total > 3 ? $"等{total}种" : "");
    }
}
internal sealed record PanelGenerationProvider(string Id, string Label, PanelGenerationModel[] Models);
internal enum PanelTone { Normal, Attention, Error }

internal sealed class PortraitSettingsPanel
{
    private static readonly Color Card = new(0.12f, 0.12f, 0.17f, 1f);
    private static readonly Color Surface = new(0.23f, 0.23f, 0.29f, 1f);
    private static readonly Color Selected = new(0.18f, 0.41f, 0.32f, 1f);
    private static readonly Color SecondaryText = new(0.80f, 0.81f, 0.86f, 1f);
    private static Color Ink(PanelTone tone) => tone switch
    {
        PanelTone.Attention => new Color(1f, 0.78f, 0.44f),
        PanelTone.Error => new Color(1f, 0.61f, 0.61f),
        _ => SecondaryText
    };

    // Retain both sides of the interop conversion for the lifetime of each button.
    private readonly List<(Button Button, Action Managed, Il2CppSystem.Action Native)> _clicks = new();
    private VisualElement? _overlay;
    private VisualElement? _mainCard;
    private Label? _status;
    private Button? _redesign;
    private Button? _preserve;
    private Label? _referenceHelp;
    private bool _hasReference;
    private string _identityMode = "redesign";
    private Button? _studio;
    private Button? _match;
    private Button? _submit;
    private Button? _generationSettings;
    private Button? _generate, _stop, _resume, _retry;
    private Label? _jobInfo, _modelDetails, _modelHistory, _catalogNotes;
    private VisualElement? _jobRow;
    private Action? _openConfiguration;
    private string _notices = "";
    private string _modelTitle = "";
    private string? _catalogReadError;
    private bool _allowJob;
    private PanelTone _jobTone;
    private bool _lostDraft;
    private PanelGenerationModel? _selectedModel;
    private Label? _generationMode;
    private VisualElement? _modelSheet, _modelCard, _choiceLayer;
    private Button? _providerChoice, _modelChoice, _expandedChoice, _saveModel;
    private ScrollView? _choiceList;
    private EventCallback<ClickEvent>? _choiceOutside;
    private EventCallback<GeometryChangedEvent>? _choiceLayout;
    private EventCallback<KeyDownEvent>? _choiceKey;
    private EventCallback<NavigationCancelEvent>? _choiceCancel;
    private EventCallback<WheelEvent>? _choiceWheel;
    private readonly List<Button> _choiceRows = new();
    private string? _draftProviderId, _draftModelId;
    private PanelGenerationProvider? DraftProvider => _catalog.FirstOrDefault(p => p.Id == _draftProviderId);
    private Action<string, string>? _selectGenerationModel;
    private static readonly PanelGenerationProvider Manual = new("manual", "手动导入",
        new[] { new PanelGenerationModel("manual", "手动生成并导入", false, false, false, true, 2, false, Array.Empty<int>()) });
    private PanelGenerationProvider[] _catalog = { Manual };
    private string? _providerId, _modelId;
    private Button? _copy;
    private Button? _import;
    private Label? _importHint;
    private Button? _materials;
    private Action? _settingsChanged;
    private Toggle? _originalToggle;
    private EventCallback<ChangeEvent<bool>>? _onOriginal;
    private EventCallback<GeometryChangedEvent>? _onPromptResize;
    private VisualElement? _originalRow;
    private Image? _originalImage;
    private Label? _originalName;
    private Label? _originalHelp;
    private string _originalLabel = "";
    private Texture2D? _originalTexture;
    private Image? _kitImage;
    private Label? _kitLabel;
    private Button? _pickKit, _removeKit, _confirmKit, _cancelKit;
    private Texture2D? _savedKitImage;
    private string _savedKitLabel = "";
    private bool _kitEditable, _kitOverride, _pendingUpload, _pendingRemoval;
    private bool KitPending => _pendingUpload || _pendingRemoval;
    private bool _busy;
    private bool _interacted;
    private bool _hasId;
    private bool _connected;
    private bool CanAct => _hasId && _connected && !_busy && !KitPending;
    private bool HasPrepared => !string.IsNullOrWhiteSpace(_prompt?.text);
    private ScrollView? _promptArea;
    private VisualElement? _promptSection;
    private Label? _prompt;
    private Label? _kitSummary;
    private Label? _portrayalSummary;
    private IReadOnlyList<PanelCandidate> _candidates = Array.Empty<PanelCandidate>();
    private string? _candidateListError;
    private string? _selectionId;
    private string? _previewId;
    private Image? _image;
    private Label? _candidateInfo;
    private Label? _referenceBadge;
    private Label? _previewDetail;
    private Button? _previous;
    private Button? _next;
    private Button? _delete;
    private string? _confirmDeleteId;
    private Button? _refresh;
    private Button? _cancelPreview;
    private Button? _accept;
    private Button? _restore;
    private bool _canRestore, _originalActive, _confirmRestore;
    public bool IsOpen => _overlay?.parent != null;
    internal bool CanOfferCleanup => IsOpen && !_interacted;
    internal int Width { get; set; } = 744;
    internal int Height { get; set; } = 704;
    internal int PromptHeight { get; set; } = 176;

    public void Open(VisualElement root, string displayName, string? verifiedId, bool hasReference,
                     Action<string, string, bool> prepare, Action refreshCandidates,
                     Action<string> selectCandidate, Action<string> deleteCandidate, Action<string> acceptCandidate, Action restoreOriginal, Action importCandidates,
                     Action<string>? copyPrompt = null, Action? cancelPreview = null,
                     Action? exportMaterials = null, Action? pickKit = null, Action? saveKit = null,
                     Action? cancelKit = null, Action? removeKit = null, Action? settingsChanged = null,
                     Action<string, string>? selectGenerationModel = null, Action? generate = null,
                     Action<bool>? controlJob = null, Action? openConfiguration = null, Action? retryConnection = null)
    {
        Close();
        ArgumentNullException.ThrowIfNull(root);
        ArgumentNullException.ThrowIfNull(prepare);
        ArgumentNullException.ThrowIfNull(refreshCandidates);
        ArgumentNullException.ThrowIfNull(selectCandidate);
        ArgumentNullException.ThrowIfNull(acceptCandidate);
        ArgumentNullException.ThrowIfNull(importCandidates);

        var overlay = new VisualElement { name = "mymod-portrait-overlay" };
        _overlay = overlay;
        _settingsChanged = settingsChanged;
        _selectGenerationModel = selectGenerationModel;
        _openConfiguration = openConfiguration;
        try
        {
            overlay.style.position = Position.Absolute;
            overlay.style.left = 0;
            overlay.style.right = 0;
            overlay.style.top = 0;
            overlay.style.bottom = 0;
            overlay.style.alignItems = Align.Center;
            overlay.style.justifyContent = Justify.Center;
            overlay.style.backgroundColor = new Color(0.02f, 0.02f, 0.04f, 0.52f);

            var card = new VisualElement { name = "mymod-portrait-settings" };
            _mainCard = card;
            card.style.width = Width;
            card.style.maxWidth = Length.Percent(96);
            card.style.height = Height;
            card.style.maxHeight = Length.Percent(96);
            card.style.paddingLeft = 20;
            card.style.paddingRight = 20;
            card.style.paddingTop = 12;
            card.style.paddingBottom = 12;
            card.style.backgroundColor = Card;
            int fontBudget = 1600;
            FontDefinition? fallback = null;
            var gameFont = FindGameFont(root, ref fontBudget, ref fallback) ?? fallback;
            if (gameFont is not null)
                card.style.unityFontDefinition = new StyleFontDefinition(gameFont);
            overlay.Add(card);

            _hasId = !string.IsNullOrWhiteSpace(verifiedId);
            string initialStatus = _hasId ? "正在读取球员资料…" : "未读到人物 ID，请重新打开球员资料页。";
            var header = new VisualElement { name = "mymod-portrait-header" };
            header.style.flexShrink = 0;
            card.Add(header);
            Text(header, "生成头像", 21);
            var identity = Row(header);
            identity.style.flexWrap = Wrap.Wrap;
            Text(identity, string.IsNullOrWhiteSpace(displayName) ? "未读到姓名" : displayName, 17)
                .style.marginRight = 12;
            Text(identity, _hasId ? "人物 ID　" + verifiedId : "未读到 ID", 13).style.color = SecondaryText;
            var generationRow = Row(header);
            generationRow.style.flexShrink = 0;
            _generationMode = Text(generationRow, "正在读取生成设置…", 13);
            _generationMode.style.flexGrow = 1;
            _generationMode.style.flexShrink = 1;
            _generationSettings = AddButton(generationRow, "生成设置", OpenModelSettings);
            _retry = AddButton(generationRow, "重试连接", () => retryConnection?.Invoke());
            ShowRetry(false);
            // Long error details stay readable without displacing the footer.
            var statusArea = new ScrollView { name = "mymod-portrait-status" };
            statusArea.style.maxHeight = 52;
            statusArea.style.flexGrow = 0;
            header.Add(statusArea);
            _status = Text(statusArea, initialStatus, 13);
            _status.style.color = SecondaryText;
            _jobRow = Row(header);
            _jobInfo = Text(_jobRow, "", 13);
            _jobInfo.style.flexGrow = _jobInfo.style.flexShrink = 1;
            _stop = AddButton(_jobRow, "停止等待", () => controlJob?.Invoke(false));
            _stop.tooltip = "停止查询或下载，服务商已接收的任务仍可能完成。";
            _resume = AddButton(_jobRow, "继续查询", () => controlJob?.Invoke(true));
            SetJobState("", false, false, false);

            var body = new ScrollView(ScrollViewMode.Vertical) { name = "mymod-portrait-body" };
            body.verticalScrollerVisibility = ScrollerVisibility.Auto;
            body.horizontalScrollerVisibility = ScrollerVisibility.Hidden;
            body.style.flexGrow = 1;
            body.style.flexBasis = 0;
            body.style.minHeight = 0;
            card.Add(body);
            var columns = new VisualElement();
            bool wide = root.worldBound.width >= 690;
            columns.style.flexDirection = wide ? FlexDirection.Row : FlexDirection.Column;
            columns.style.flexShrink = 0;
            body.Add(columns);
            var settings = new VisualElement();
            settings.style.flexGrow = 1;
            settings.style.minWidth = 0;
            if (wide) settings.style.flexBasis = 0;
            columns.Add(settings);

            Text(settings, "照片风格", 15).style.marginTop = 10;
            var choices = Row(settings);
            string style = "studio";
            void SelectStyle(string value)
            {
                if (_busy || KitPending) return;
                if (style != value) ClearPrepared();
                style = value;
                MarkChoice(_studio!, "定妆半身照", style == "studio");
                MarkChoice(_match!, "赛场近景照", style == "match");
            }
            _studio = AddButton(choices, "定妆半身照", () => SelectStyle("studio"));
            _match = AddButton(choices, "赛场近景照", () => SelectStyle("match"));
            _studio.style.flexGrow = 1;
            _match.style.flexGrow = 1;
            _match.style.marginLeft = 8;
            SelectStyle(style);

            Text(settings, "人物相貌", 15).style.marginTop = 14;
            var identities = Row(settings);
            _redesign = AddButton(identities, "重新设计", () => SelectIdentity("redesign"));
            _preserve = AddButton(identities, "保留长相", () => SelectIdentity("preserve"));
            _redesign.style.flexGrow = 1;
            _preserve.style.flexGrow = 1;
            _preserve.style.marginLeft = 8;
            _referenceHelp = Text(settings, "", 13);
            _referenceHelp.style.color = SecondaryText;
            SetReferenceAvailable(hasReference);

            _originalToggle = new Toggle("参考本人的原 3D 头像");
            _originalToggle.labelElement.style.color = Color.white;
            settings.Add(_originalToggle);
            _originalHelp = Text(settings, "", 13);
            _originalHelp.style.color = SecondaryText;
            _originalRow = Row(settings);
            _originalImage = Thumbnail(_originalRow);
            _originalName = Text(_originalRow, "", 13);
            _originalName.style.flexShrink = 1;
            Action<ChangeEvent<bool>> onOriginal = _ =>
            {
                if (!ReferenceEquals(_overlay, overlay)) return;
                _interacted = true;
                ClearDeleteConfirmation();
                ClearPrepared();
                UpdateOriginalControls();
            };
            _onOriginal = onOriginal;
            _originalToggle.RegisterCallback<ChangeEvent<bool>>(_onOriginal);
            SetOriginalPortrait(null, "");

            Text(settings, "球衣与照片", 15).style.marginTop = 10;
            var kitRow = Row(settings);
            _kitImage = Thumbnail(kitRow);
            _kitLabel = Text(kitRow, "正在读取球衣…", 13);
            _kitLabel.style.flexShrink = 1;
            var kitActions = Row(settings);
            kitActions.style.flexWrap = Wrap.Wrap;
            _pickKit = AddButton(kitActions, "上传球衣", () => pickKit?.Invoke());
            _confirmKit = AddButton(kitActions, "保存球衣", () =>
            {
                if (_pendingRemoval) removeKit?.Invoke();
                else if (_pendingUpload) saveKit?.Invoke();
            });
            _import = AddButton(kitActions, "导入候选", () =>
            {
                if (CanAct && HasPrepared) importCandidates();
            });
            _pickKit.style.flexShrink = _confirmKit.style.flexShrink = _import.style.flexShrink = 0;
            _import.style.marginLeft = 8;
            _removeKit = AddButton(kitActions, "移除参考图", () =>
            {
                _pendingRemoval = true;
                _kitLabel.text = "移除这款球衣后，将沿用游戏配色。";
                SetStatus("请确认是否移除球衣参考图。");
                SetBusy(_busy);
            });
            _cancelKit = AddButton(kitActions, "取消更改", () =>
            {
                bool releaseDraft = _pendingUpload;
                RestoreKit();
                if (releaseDraft) cancelKit?.Invoke();
                SetStatus("已取消更改，继续使用当前球衣。");
            });
            _removeKit.style.flexShrink = _cancelKit.style.flexShrink = 0;
            _removeKit.style.marginLeft = _cancelKit.style.marginLeft = 8;
            SetKit("正在读取球衣…", null, false, false);

            _importHint = Text(settings, "", 13);
            _importHint.style.color = SecondaryText;
            _importHint.style.marginTop = 4;
            _importHint.style.flexShrink = 1;

            _promptSection = new VisualElement { name = "mymod-portrait-prompt" };
            _promptSection.style.display = DisplayStyle.None;
            _promptSection.style.flexDirection = FlexDirection.Column;
            _promptSection.style.flexShrink = 0;
            _promptSection.style.marginTop = 10;
            _promptSection.style.backgroundColor = Surface;
            settings.Add(_promptSection);
            var promptHeading = Row(_promptSection);
            promptHeading.style.height = 44;
            promptHeading.style.flexShrink = 0;
            Text(promptHeading, "照片描述", 14).style.flexGrow = 1;
            AddButton(promptHeading, "上翻", () => ScrollPage(-1));
            AddButton(promptHeading, "下翻", () => ScrollPage(1)).style.marginRight = 4;
            if (copyPrompt != null)
            {
                _copy = AddButton(promptHeading, "复制描述", () =>
                {
                    string? text = _prompt?.text;
                    if (!_busy && !string.IsNullOrWhiteSpace(text)) copyPrompt(text);
                });
            }
            _kitSummary = Text(_promptSection, "", 13);
            _kitSummary.pickingMode = PickingMode.Position;
            _kitSummary.style.color = SecondaryText;
            _kitSummary.style.minHeight = 24;
            _kitSummary.style.flexShrink = 0;
            _portrayalSummary = Text(_promptSection, "", 13);
            _portrayalSummary.style.color = SecondaryText;
            _portrayalSummary.style.flexShrink = 0;
            _promptArea = new ScrollView(ScrollViewMode.Vertical) { name = "mymod-portrait-prompt-area" };
            _promptArea.style.height = PromptHeight;
            _promptArea.style.flexShrink = 0;
            _promptArea.verticalScrollerVisibility = ScrollerVisibility.AlwaysVisible;
            _promptArea.horizontalScrollerVisibility = ScrollerVisibility.Hidden;
            _promptArea.nestedInteractionKind = ScrollView.NestedInteractionKind.StopScrolling;
            _promptArea.contentContainer.style.flexShrink = 0;
            _promptArea.contentContainer.style.width = Length.Percent(100);
            _promptSection.Add(_promptArea);
            _prompt = Text(_promptArea, "", 14);
            _prompt.name = "mymod-portrait-prompt-text";
            _prompt.pickingMode = PickingMode.Position;
            _prompt.style.flexShrink = 0;
            _prompt.style.marginLeft = 4;
            _prompt.style.marginRight = 4;
            _onPromptResize = (Action<GeometryChangedEvent>)(_ => MeasurePrompt());
            _promptArea.contentViewport.RegisterCallback<GeometryChangedEvent>(_onPromptResize);
            if (exportMaterials != null)
            {
                _materials = AddButton(_promptSection, "导出描述和参考图", () =>
                {
                    if (CanAct && HasPrepared) exportMaterials();
                });
                _materials.tooltip = "手动生图时可导出素材，生成后点“导入候选”选取照片。";
            }

            var gallery = new VisualElement { name = "mymod-portrait-gallery" };
            gallery.style.width = 272;
            gallery.style.maxWidth = Length.Percent(100);
            gallery.style.flexShrink = 0;
            if (wide) gallery.style.marginLeft = 18;
            columns.Add(gallery);
            var galleryHeading = Row(gallery);
            Text(galleryHeading, "候选头像", 16).style.flexGrow = 1;
            _delete = AddButton(galleryHeading, "删除候选", () => ConfirmDelete(deleteCandidate), deleteButton: true);
            _delete.style.height = 27;
            _delete.style.fontSize = 12;
            _delete.style.paddingLeft = _delete.style.paddingRight = 6;
            _delete.style.marginRight = 6;
            _delete.style.backgroundColor = new Color(0.42f, 0.20f, 0.23f);
            _refresh = AddButton(galleryHeading, "刷新候选", () =>
            {
                if (CanAct) refreshCandidates();
            });
            _candidateInfo = Text(gallery, "", 13);
            _referenceBadge = Text(gallery, "保留长相时参考这张脸", 12);
            var badge = _referenceBadge.style;
            badge.alignSelf = Align.FlexStart;
            badge.paddingLeft = badge.paddingRight = 6;
            badge.paddingTop = badge.paddingBottom = 2;
            badge.color = new Color(0.77f, 0.88f, 0.99f);
            badge.backgroundColor = new Color(0.15f, 0.22f, 0.31f);
            badge.borderLeftWidth = badge.borderRightWidth = badge.borderTopWidth = badge.borderBottomWidth = 1;
            badge.borderLeftColor = badge.borderRightColor = badge.borderTopColor = badge.borderBottomColor = new Color(0.43f, 0.60f, 0.78f);
            _image = new Image { name = "mymod-portrait-preview", scaleMode = ScaleMode.ScaleToFit };
            _image.style.width = 256;
            _image.style.height = 256;
            _image.style.maxWidth = Length.Percent(100);
            _image.style.backgroundColor = Surface;
            _image.style.display = DisplayStyle.None;
            gallery.Add(_image);
            _previewDetail = Text(gallery, "", 13);
            _previewDetail.style.color = SecondaryText;
            var navigation = Row(gallery);
            _previous = AddButton(navigation, "上一张", () => Navigate(-1, selectCandidate));
            _next = AddButton(navigation, "下一张", () => Navigate(1, selectCandidate));
            _previous.style.flexGrow = 1;
            _next.style.flexGrow = 1;
            _next.style.marginLeft = 8;
            var footer = Row(card);
            footer.name = "mymod-portrait-actions";
            footer.style.flexShrink = 0;
            footer.style.flexWrap = Wrap.Wrap;
            footer.style.marginTop = 6;
            footer.style.paddingTop = 6;
            footer.style.borderTopWidth = 1;
            footer.style.borderTopColor = Surface;
            _generate = AddButton(footer, "生成照片", () =>
            {
                if (CanAct && HasPrepared && _allowJob) generate?.Invoke();
            });
            _submit = AddButton(footer, "准备描述", () =>
            {
                if (!CanAct) return;
                ClearPrepared();
                SetStatus("正在准备照片描述…");
                prepare(style, _identityMode, _originalToggle.value);
            });
            _submit.style.marginLeft = 4;
            _submit.style.flexGrow = 1;
            _accept = AddButton(footer, "采用到游戏", () =>
            {
                int index = SelectionIndex();
                if (!CanAct || index < 0 || _candidates[index].AppliedToGame || _previewId != _candidates[index].Id) return;
                acceptCandidate(_candidates[index].Id);
            });
            _accept.style.flexGrow = 1;
            _accept.style.marginLeft = 12;
            _accept.style.backgroundColor = Selected;
            _restore = AddButton(footer, "恢复游戏原头像", () =>
            {
                if (!CanAct || !_canRestore) return;
                if (_confirmRestore) restoreOriginal();
                else
                {
                    _confirmRestore = true;
                    SetStatus("撤下这名球员的项目头像？候选和已认可的人像会保留。");
                    UpdateGalleryControls();
                }
            });
            _restore.tooltip = "撤下本工具为当前球员应用的头像，保留候选和身份参考。";
            _cancelPreview = AddButton(footer, "取消预览", () =>
            {
                if (_busy) return;
                if (_confirmRestore)
                {
                    _confirmRestore = false;
                    SetStatus("已取消恢复。");
                    UpdateGalleryControls();
                    return;
                }
                _selectionId = null;
                SetPreview(null, null, "已取消预览。可继续选择候选。");
                cancelPreview?.Invoke();
            });
            _cancelPreview.style.marginLeft = 4;
            AddButton(footer, "关闭", Close).style.marginLeft = 4;
            SetCandidates(Array.Empty<PanelCandidate>());
            SetBusy(false);
            root.Add(overlay);
            overlay.BringToFront();
        }
        catch
        {
            Close();
            throw;
        }
    }

    // Async work is marshalled back to the Unity thread by the caller.
    public void SetGenerationCatalog(PanelGenerationProvider[] providers, string? providerId, string? modelId, string notices)
    {
        if (_generationMode is null) return;
        var previousCatalog = _catalog;
        var previousProvider = DraftProvider;
        _catalog = providers.Length == 0 ? new[] { Manual } : providers;
        _notices = notices;
        var provider = _catalog.FirstOrDefault(p => p.Id == providerId);
        var model = provider?.Models.FirstOrDefault(m => m.Id == modelId);
        SetModel(provider, model);
        if (_modelSheet?.style.display.value != DisplayStyle.Flex) return;
        var draft = DraftProvider;
        // Rows reuse click callbacks by index. Close the popup if those IDs moved or disappeared.
        if (_expandedChoice != null && (_expandedChoice == _providerChoice
            ? !previousCatalog.Select(p => p.Id).SequenceEqual(_catalog.Select(p => p.Id))
            : draft == null || previousProvider == null ||
              !previousProvider.Models.Select(m => m.Id).SequenceEqual(draft.Models.Select(m => m.Id))))
            ExpandChoices(null);
        if ((_draftProviderId != null && draft == null) ||
            (_draftModelId != null && draft?.Models.Any(m => m.Id == _draftModelId) != true))
        {
            _draftProviderId = draft?.Id;
            _draftModelId = null;
            _lostDraft = true;
            ExpandChoices(null);
        }
        DisplayModelChoices();
    }

    private void SetModel(PanelGenerationProvider? provider, PanelGenerationModel? model)
    {
        _providerId = provider?.Id;
        _modelId = model?.Id;
        _selectedModel = model;
        _modelTitle = model == null ? "请在生成设置中选择有效模型。" : _providerId == "manual"
            ? "手动导入" : provider!.Label + " · " + model.Label + " · " + Availability(model);
        SetBusy(_busy);
    }

    private static string Availability(PanelGenerationModel model) => !model.Adapter ? "协议暂未接通" :
        !model.Credential ? "凭据未配置" : model.Ready ? "凭据已配置" : "连接设置不完整";

    private void BuildModelSettings(VisualElement overlay)
    {
        _modelSheet = new VisualElement { name = "mymod-generation-settings" };
        _modelSheet.style.position = Position.Absolute;
        _modelSheet.style.left = _modelSheet.style.right = 0;
        _modelSheet.style.top = _modelSheet.style.bottom = 0;
        _modelSheet.style.alignItems = Align.Center;
        _modelSheet.style.justifyContent = Justify.Center;
        _modelSheet.style.backgroundColor = new Color(0.02f, 0.02f, 0.04f, 0.72f);
        _modelSheet.style.display = DisplayStyle.None;
        overlay.Add(_modelSheet);
        var card = _modelCard = new VisualElement();
        if (_mainCard is not null) _modelSheet.style.unityFontDefinition = _mainCard.style.unityFontDefinition;
        card.style.width = 420;
        card.style.maxWidth = Length.Percent(94);
        card.style.maxHeight = Length.Percent(96);
        card.style.paddingLeft = card.style.paddingRight = 16;
        card.style.paddingTop = card.style.paddingBottom = 14;
        card.style.backgroundColor = Card;
        _modelSheet.Add(card);
        Text(card, "生成设置", 18);
        _providerChoice = AddModelSelector(card, "服务商");
        _modelChoice = AddModelSelector(card, "生图模型");
        _modelDetails = Text(card, "", 13);
        _modelDetails.style.marginBottom = 0;
        _modelHistory = Text(card, "", 13);
        foreach (var line in new[] { _modelDetails, _modelHistory })
        {
            line.style.height = line.style.minHeight = 20;
            line.style.flexShrink = 0;
            line.style.whiteSpace = WhiteSpace.NoWrap;
            line.style.overflow = Overflow.Hidden;
            line.style.textOverflow = TextOverflow.Ellipsis;
        }
        var notices = new ScrollView();
        notices.style.maxHeight = 80;
        card.Add(notices);
        _catalogNotes = Text(notices, "", 13);
        AddButton(card, "打开 providers.json", () => _openConfiguration?.Invoke());
        var actions = Row(card);
        actions.style.justifyContent = Justify.FlexEnd;
        AddButton(actions, "取消", HideModelSettings);
        _saveModel = AddButton(actions, "保存选择", () =>
        {
            var provider = DraftProvider;
            var model = provider?.Models.FirstOrDefault(m => m.Id == _draftModelId);
            if (_busy || KitPending || provider == null || model == null) return;
            bool changed = provider.Id != _providerId || model.Id != _modelId;
            if (changed)
            {
                _selectGenerationModel?.Invoke(provider.Id, model.Id);
                ClearPrepared();
            }
            SetModel(provider, model);
            HideModelSettings();
        });
        _saveModel.style.backgroundColor = Selected;
        BuildChoicePopup();
    }

    private void BuildChoicePopup()
    {
        var layer = _choiceLayer = new VisualElement { name = "mymod-model-popup" };
        layer.style.position = Position.Absolute;
        layer.style.left = layer.style.right = layer.style.top = layer.style.bottom = 0;
        layer.style.display = DisplayStyle.None;
        _modelSheet!.Add(layer);
        _choiceList = new ScrollView(ScrollViewMode.Vertical);
        _choiceList.style.position = Position.Absolute;
        _choiceList.style.backgroundColor = Card;
        _choiceList.horizontalScrollerVisibility = ScrollerVisibility.Hidden;
        layer.Add(_choiceList);

        // This full-sheet hit surface keeps an outside click off the controls underneath.
        _choiceOutside = (Action<ClickEvent>)(evt =>
        {
            if (_expandedChoice == null || _choiceList.worldBound.Contains(evt.position)) return;
            var other = _expandedChoice == _providerChoice ? _modelChoice : _providerChoice;
            ExpandChoices(other != null && other.enabledSelf && other.worldBound.Contains(evt.position) ? other : null);
            DisplayModelChoices();
            evt.StopPropagation();
        });
        _choiceWheel = (Action<WheelEvent>)(evt => evt.StopPropagation());
        _choiceKey = (Action<KeyDownEvent>)(evt =>
        {
            if (evt.keyCode == KeyCode.Escape) DismissChoices(evt);
        });
        _choiceCancel = (Action<NavigationCancelEvent>)(evt => DismissChoices(evt));
        _choiceLayout = (Action<GeometryChangedEvent>)(_ => PositionChoices());
        layer.RegisterCallback<ClickEvent>(_choiceOutside);
        layer.RegisterCallback<WheelEvent>(_choiceWheel);
        _modelSheet.RegisterCallback<KeyDownEvent>(_choiceKey, TrickleDown.TrickleDown);
        _modelSheet.RegisterCallback<NavigationCancelEvent>(_choiceCancel, TrickleDown.TrickleDown);
        _modelCard!.RegisterCallback<GeometryChangedEvent>(_choiceLayout);
    }

    private void DismissChoices(EventBase evt)
    {
        if (_expandedChoice == null) return;
        evt.StopImmediatePropagation();
        ExpandChoices(null);
        DisplayModelChoices();
    }

    private void PositionChoices()
    {
        if (_expandedChoice == null) return;
        var sheet = _modelSheet!;
        var anchor = UnityEngine.UIElements.VisualElementExtensions.WorldToLocal(sheet, _expandedChoice.worldBound);
        int count = _expandedChoice == _providerChoice ? _catalog.Length : DraftProvider!.Models.Length;
        float height = Math.Min(count, 5) * 38;
        float below = sheet.contentRect.height - anchor.yMax;
        bool above = below < height && anchor.yMin > below;
        height = Math.Clamp(above ? anchor.yMin : below, 0f, height);
        _choiceList!.style.left = anchor.xMin;
        _choiceList.style.top = above ? anchor.yMin - height : anchor.yMax;
        _choiceList.style.width = anchor.width;
        _choiceList.style.height = height;
    }

    private void OpenModelSettings()
    {
        if (_busy || KitPending || _overlay is null) return;
        if (_modelSheet is null) BuildModelSettings(_overlay);
        _lostDraft = false;
        _draftProviderId = _providerId;
        _draftModelId = _modelId;
        DisplayModelChoices();
        _mainCard?.SetEnabled(false);
        _modelSheet!.style.display = DisplayStyle.Flex;
        _modelSheet.BringToFront();
    }

    private void HideModelSettings()
    {
        ExpandChoices(null);
        if (_modelSheet is not null) _modelSheet.style.display = DisplayStyle.None;
        _mainCard?.SetEnabled(true);
    }

    private Button AddModelSelector(VisualElement card, string title)
    {
        Text(card, title, 13).style.color = SecondaryText;
        Button? button = null;
        button = AddButton(card, "", () =>
        {
            ExpandChoices(_expandedChoice == button ? null : button);
            DisplayModelChoices();
        });
        button.style.unityTextAlign = TextAnchor.MiddleLeft;
        return button;
    }

    private void ExpandChoices(Button? selector)
    {
        _expandedChoice = selector;
        _choiceLayer!.style.display = selector == null ? DisplayStyle.None : DisplayStyle.Flex;
        if (selector == null) return;
        selector.Focus();
        _choiceList!.scrollOffset = Vector2.zero;
    }

    private void SelectDraftOption(int index)
    {
        if (_expandedChoice == null) return;
        if (_expandedChoice == _providerChoice)
        {
            var provider = _catalog[index];
            if (provider.Id != _draftProviderId)
            {
                _draftProviderId = provider.Id;
                _draftModelId = provider.Id == _providerId ? _modelId : provider.Models[0].Id;
            }
        }
        else _draftModelId = DraftProvider!.Models[index].Id;
        _lostDraft = false;
        ExpandChoices(null);
        DisplayModelChoices();
    }

    private void DisplayModelChoices()
    {
        var provider = DraftProvider;
        var model = provider?.Models.FirstOrDefault(m => m.Id == _draftModelId);
        bool showProviders = _expandedChoice == _providerChoice;
        _providerChoice!.text = (provider?.Label ?? "请选择服务商") + (showProviders ? "  ▲" : "  ▼");
        _modelChoice!.text = (model?.Label ?? "请选择模型") + (_expandedChoice == _modelChoice ? "  ▲" : "  ▼");
        _modelChoice.SetEnabled(provider != null);
        _saveModel!.SetEnabled(model != null && !_busy && !KitPending);
        bool manual = provider?.Id == "manual";
        _modelDetails!.text = model == null ? "" : manual ? "手动准备、导入和预览，无需凭据。"
            : Availability(model) + " · " + model.Configuration;
        _modelHistory!.text = model == null || manual ? "" : model.OutputHistory();
        _catalogNotes!.text = _lostDraft ? ("正在浏览的选项已移除，请重新选择。\n" + _notices).TrimEnd() : _notices;
        _catalogNotes.style.color = Ink(_notices.Length > 0 ? PanelTone.Error : PanelTone.Attention);
        _modelDetails.style.color = Ink(model?.Ready == true || manual ? PanelTone.Normal : PanelTone.Attention);
        if (_expandedChoice == null) return;

        int count = showProviders ? _catalog.Length : provider!.Models.Length;
        PositionChoices();
        // Reuse the option buttons and their IL2CPP callbacks while this panel is open.
        while (_choiceRows.Count < count)
        {
            int index = _choiceRows.Count;
            var row = AddButton(_choiceList!, "", () => SelectDraftOption(index));
            row.style.flexShrink = 0;
            row.style.unityTextAlign = TextAnchor.MiddleLeft;
            _choiceRows.Add(row);
        }
        for (int i = 0; i < _choiceRows.Count; i++)
        {
            var row = _choiceRows[i];
            row.style.display = i < count ? DisplayStyle.Flex : DisplayStyle.None;
            if (i >= count) continue;
            if (showProviders) MarkChoice(row, _catalog[i].Label, _catalog[i].Id == _draftProviderId);
            else MarkChoice(row, provider!.Models[i].Label, provider.Models[i].Id == _draftModelId);
        }
    }

    public void ShowRetry(bool visible)
    {
        if (_retry != null) _retry.style.display = visible ? DisplayStyle.Flex : DisplayStyle.None;
    }

    public void SetCatalogReadError(string? error)
    {
        if (_generationMode == null || _catalogReadError == error) return;
        _catalogReadError = error;
        _generationMode.tooltip = error ?? "";
        UpdateGenerateButton();
    }

    public void SetJobState(string message, bool canGenerate, bool canStop, bool canResume, PanelTone tone = PanelTone.Normal)
    {
        _allowJob = canGenerate;
        _jobTone = tone;
        if (_jobRow == null || _jobInfo == null || _stop == null || _resume == null) return;
        _jobInfo.text = message;
        _jobInfo.style.color = Ink(tone);
        _jobRow.style.display = string.IsNullOrEmpty(message) && !canStop && !canResume ? DisplayStyle.None : DisplayStyle.Flex;
        _stop.style.display = canStop ? DisplayStyle.Flex : DisplayStyle.None;
        _resume.style.display = canResume ? DisplayStyle.Flex : DisplayStyle.None;
        UpdateGenerateButton();
    }

    private (string? Reason, PanelTone Tone) GenerateBlock()
    {
        if (!_hasId) return ("请先打开能确认身份的球员页。", PanelTone.Attention);
        if (!_connected) return ("正在等待本地组件连接。", PanelTone.Normal);
        if (KitPending) return ("请先保存或取消球衣更改。", PanelTone.Attention);
        if (_busy) return ("请等待当前操作完成。", PanelTone.Normal);
        if (_selectedModel == null) return ("请在生成设置中选择有效模型。", PanelTone.Attention);
        if (_providerId == "manual") return ("手动模式可准备描述和导入候选，自动生成请切换模型。", PanelTone.Attention);
        if (!_selectedModel.Adapter) return ("请换用已接通的模型。", PanelTone.Attention);
        if (!_selectedModel.Credential) return ("请在生成设置中打开配置并填写凭据。", PanelTone.Attention);
        if (!_selectedModel.Ready) return ("请在生成设置中检查连接配置。", PanelTone.Attention);
        if (_selectedModel.ReferenceLimit == 0 && _identityMode == "preserve")
            return ("当前接入未启用人脸参考，请更换支持参考图的模型，或选择重新设计。", PanelTone.Attention);
        if (_selectedModel.ReferenceLimit == 0 && _originalToggle?.value == true)
            return ("当前接入未启用参考图，请更换模型或关闭原 3D 参考。", PanelTone.Attention);
        if (!_allowJob && !string.IsNullOrEmpty(_jobInfo?.text)) return (_jobInfo.text, _jobTone);
        if (!HasPrepared) return ("请先准备描述。", PanelTone.Normal);
        if (!_allowJob) return ("正在核对已有任务…", PanelTone.Normal);
        return (null, PanelTone.Normal);
    }

    private void UpdateGenerateButton()
    {
        if (_generate == null) return;
        var (reason, tone) = GenerateBlock();
        if (_generationMode != null)
        {
            bool jobExplains = reason != null && reason == _jobInfo?.text;
            _generationMode.text = (_modelTitle.Length > 0 ? _modelTitle : "正在读取生成设置…")
                + (reason != null && !jobExplains && reason != _modelTitle ? " · " + reason : "")
                + (_catalogReadError != null ? " · 目录读取失败，正在重查…" : _notices.Length > 0 ? "（配置错误见生成设置）" : "");
            _generationMode.style.color = Ink(_catalogReadError != null ? PanelTone.Error : jobExplains ? PanelTone.Normal : tone);
        }
        _generate.SetEnabled(reason == null);
        _generate.tooltip = reason ?? "使用本次描述及参考生成候选照片。";
    }

    public void SetStatus(string message, PanelTone tone = PanelTone.Normal)
    {
        if (_status == null) return;
        _status.text = message;
        _status.style.color = Ink(tone);
    }

    public void SetConnected(bool connected)
    {
        if (_overlay is null) return;
        _connected = connected;
        SetBusy(_busy);
    }

    public void SetBusy(bool busy)
    {
        if (_overlay is null) return;
        _busy = busy;
        if (busy)
        {
            _confirmRestore = false;
            _confirmDeleteId = null;
        }
        _stop?.SetEnabled(!busy);
        _resume?.SetEnabled(!busy);
        bool edit = !busy && !KitPending;
        _studio?.SetEnabled(edit);
        _match?.SetEnabled(edit);
        _redesign?.SetEnabled(edit);
        _preserve?.SetEnabled(_hasReference && edit);
        _submit?.SetEnabled(CanAct && _selectedModel != null);
        _generationSettings?.SetEnabled(edit);
        _saveModel?.SetEnabled(edit && _draftModelId != null);
        UpdateOriginalControls();
        UpdateKitControls();
        UpdateImportControls();
        UpdateGalleryControls();
    }

    public void SetReferenceAvailable(bool available)
    {
        if (_redesign is null || _preserve is null || _referenceHelp is null) return;
        _hasReference = available;
        if (!available && _identityMode == "preserve")
        {
            _identityMode = "redesign";
            ClearPrepared();
        }
        MarkChoice(_redesign, "重新设计", _identityMode == "redesign");
        MarkChoice(_preserve, "保留长相", _identityMode == "preserve");
        _preserve.SetEnabled(available && !_busy && !KitPending);
        _referenceHelp.text = available ? "保留长相会沿用已认可的人像。" : "采用一张人像后可保留长相。";
        UpdateOriginalControls();
    }

    private void SelectIdentity(string mode)
    {
        if (_busy || KitPending || (!_hasReference && mode == "preserve") || _identityMode == mode) return;
        _identityMode = mode;
        MarkChoice(_redesign!, "重新设计", mode == "redesign");
        MarkChoice(_preserve!, "保留长相", mode == "preserve");
        UpdateOriginalControls();
        ClearPrepared();
    }

    public void SetOriginalPortrait(Texture2D? image, string label)
    {
        if (_originalImage is null || _originalToggle is null) return;
        if (_originalToggle.value && (_originalTexture != image || _originalLabel != label))
        {
            _originalToggle.SetValueWithoutNotify(false);
            ClearPrepared();
        }
        _originalTexture = image;
        _originalLabel = label;
        _originalImage.image = image;
        _originalName!.text = label;
        UpdateOriginalControls();
    }

    private void UpdateOriginalControls()
    {
        if (_originalToggle is null || _originalRow is null || _originalHelp is null) return;
        bool redesign = _identityMode == "redesign";
        bool available = redesign && _originalTexture != null;
        if (!available) _originalToggle.SetValueWithoutNotify(false);
        _originalToggle.SetEnabled(available && !_busy && !KitPending);
        _originalRow.style.display = _originalToggle.value ? DisplayStyle.Flex : DisplayStyle.None;
        _originalHelp.text = !redesign ? "保留长相只参考已认可的人像。"
            : _originalTexture == null ? "此球员暂无可用的原 3D 头像。" : "";
        _originalHelp.style.display = available ? DisplayStyle.None : DisplayStyle.Flex;
        UpdateGenerateButton();
    }

    public void SetKit(string summary, Texture2D? image, bool canEdit, bool hasOverride)
    {
        if (_kitLabel is null) return;
        if (KitPending || _savedKitLabel != summary || _kitOverride != hasOverride) ClearPrepared();
        _savedKitLabel = summary;
        _savedKitImage = image;
        _kitOverride = hasOverride;
        _kitEditable = canEdit;
        RestoreKit();
    }

    public void SetPendingKit(string filename, Texture2D image)
    {
        if (_kitLabel is null || _kitImage is null) return;
        _pendingUpload = true;
        _pendingRemoval = false;
        _kitLabel.text = "待保存：" + filename;
        _kitImage.image = image;
        _kitImage.style.display = DisplayStyle.Flex;
        SetStatus("请核对球衣预览，再保存或取消。");
        SetBusy(_busy);
    }

    private void RestoreKit()
    {
        if (_kitImage is null || _kitLabel is null) return;
        _pendingUpload = _pendingRemoval = false;
        _kitImage.image = _savedKitImage;
        _kitImage.style.display = _savedKitImage == null ? DisplayStyle.None : DisplayStyle.Flex;
        _kitLabel.text = _savedKitLabel;
        SetBusy(_busy);
    }

    private void UpdateKitControls()
    {
        if (_pickKit is null || _removeKit is null || _confirmKit is null || _cancelKit is null) return;
        _pickKit.text = _kitOverride ? "更换球衣" : "上传球衣";
        _pickKit.style.display = KitPending ? DisplayStyle.None : DisplayStyle.Flex;
        _removeKit.style.display = !KitPending && _kitOverride ? DisplayStyle.Flex : DisplayStyle.None;
        _confirmKit.text = _pendingRemoval ? "确认移除" : "保存球衣";
        _confirmKit.style.display = _cancelKit.style.display = KitPending ? DisplayStyle.Flex : DisplayStyle.None;
        bool edit = !_busy && _hasId && _connected && _kitEditable;
        _pickKit.SetEnabled(edit);
        _removeKit.SetEnabled(edit);
        _confirmKit.SetEnabled(edit);
        _cancelKit.SetEnabled(!_busy);
    }

    private static void MarkChoice(Button button, string title, bool selected)
    {
        button.text = selected ? title + "（已选）" : title;
        button.style.backgroundColor = selected ? Selected : Surface;
    }

    public void SetPrompt(string text, string? kitSummary = null, string? portrayalSummary = null)
    {
        if (_promptSection is null || _prompt == null || _promptArea == null || _kitSummary is null) return;
        _prompt.text = text;
        string summary = kitSummary ?? "";
        _kitSummary.text = summary.Length > 84 ? summary[..84] + "…" : summary;
        _kitSummary.tooltip = summary;
        _kitSummary.style.display = summary.Length == 0 ? DisplayStyle.None : DisplayStyle.Flex;
        if (_portrayalSummary is not null)
        {
            _portrayalSummary.text = portrayalSummary ?? "";
            _portrayalSummary.style.display = string.IsNullOrWhiteSpace(portrayalSummary) ? DisplayStyle.None : DisplayStyle.Flex;
        }
        bool hasPrompt = !string.IsNullOrWhiteSpace(text);
        if (_submit is not null) _submit.text = hasPrompt ? "重新准备描述" : "准备描述";
        _promptSection.style.display = hasPrompt ? DisplayStyle.Flex : DisplayStyle.None;
        _promptArea.scrollOffset = Vector2.zero;
        if (hasPrompt)
        {
            MeasurePrompt();
            _promptArea.schedule.Execute((Il2CppSystem.Action)(Action)LogPromptLayout).StartingIn(300);
        }
        UpdateImportControls();
    }

    private void MeasurePrompt()
    {
        if (_promptArea == null || _prompt == null || string.IsNullOrEmpty(_prompt.text)) return;
        // The unconstrained scroll content can otherwise measure the label as a single wide line.
        float width = Mathf.Floor(_promptArea.contentViewport.contentRect.width - 8f);
        if (!(width > 0)) return;
        var size = _prompt.MeasureTextSize(_prompt.text, width, VisualElement.MeasureMode.Exactly,
                                           0, VisualElement.MeasureMode.Undefined);
        float height = Mathf.Ceil(size.y) + 4;
        _prompt.style.width = width;
        _prompt.style.height = height;
        _promptArea.contentContainer.style.minHeight = height + 4;
    }

    private void LogPromptLayout()
    {
        if (_promptArea == null || _prompt == null || string.IsNullOrEmpty(_prompt.text)) return;
        Plugin.Instance?.Log.LogInfo($"Prompt scroll: viewport={_promptArea.contentViewport.layout.size}, " +
            $"content={_promptArea.contentContainer.layout.size}, label={_prompt.layout.size}, max={_promptArea.verticalScroller.highValue}");
    }

    private void ScrollPage(int direction)
    {
        if (_promptArea == null) return;
        var bar = _promptArea.verticalScroller;
        float page = Math.Max(1f, _promptArea.contentViewport.layout.height - 28f);
        bar.value = Mathf.Clamp(bar.value + direction * page, bar.lowValue, bar.highValue);
    }

    private void UpdateImportControls()
    {
        bool prepared = HasPrepared;
        bool ready = CanAct && prepared;
        if (_importHint != null)
            _importHint.text = KitPending ? "先保存或取消球衣更改" :
                prepared ? "将外部生成的照片加入预览" : "先准备描述，再导入生成好的照片";
        _import?.SetEnabled(ready);
        _materials?.SetEnabled(ready);
        _copy?.SetEnabled(ready);
    }

    private void ClearPrepared()
    {
        bool hadRequest = HasPrepared;
        SetPrompt("");
        if (hadRequest)
        {
            _settingsChanged?.Invoke();
            SetStatus("请按当前设置重新准备描述。");
        }
    }

    public void SetCandidates(IReadOnlyList<PanelCandidate> items, bool canRestore = false, bool originalActive = false)
    {
        if (_image is null) return;
        _canRestore = canRestore;
        _originalActive = originalActive;
        _confirmRestore = false;
        _confirmDeleteId = null;
        _candidateListError = null;
        _candidates = items;
        if (SelectionIndex() < 0)
        {
            _selectionId = null;
            SetPreview(null, null, items.Count == 0
                ? "暂无候选。准备描述并导入生成的图片后，可在这里预览。"
                : "选择候选以查看预览。");
        }
        else UpdateGalleryControls();
    }

    public void SetCandidateListError(string message)
    {
        _candidateListError = message;
        if (_candidates.Count == 0 && _previewDetail != null) _previewDetail.text = "可点“刷新候选”重试。";
        UpdateGalleryControls();
    }

    // Texture allocation and disposal belong to the caller, on Unity's main thread.
    public void SetPreview(Texture2D? texture, string? candidateId, string detail, PanelTone tone = PanelTone.Normal)
    {
        if (_image is null || _previewDetail is null) return;
        if (texture is not null && (candidateId is null || candidateId != _selectionId)) return;
        if (candidateId != null)
        {
            if (candidateId != _selectionId) _confirmDeleteId = null;
            _selectionId = candidateId;
            if (SelectionIndex() < 0)
            {
                texture = null;
                _selectionId = null;
                detail = "该候选已离开本次列表。请刷新候选。";
            }
        }
        bool visible = texture is not null && candidateId != null;
        _previewId = visible ? candidateId : null;
        _image.image = visible ? texture : null;
        _image.style.display = visible ? DisplayStyle.Flex : DisplayStyle.None;
        _previewDetail.text = detail;
        _previewDetail.style.color = Ink(tone);
        _previewDetail.style.display = string.IsNullOrEmpty(detail) ? DisplayStyle.None : DisplayStyle.Flex;
        UpdateGalleryControls();
    }

    private int SelectionIndex()
    {
        if (_selectionId == null) return -1;
        for (int i = 0; i < _candidates.Count; i++)
            if (_candidates[i].Id == _selectionId) return i;
        return -1;
    }

    private void Navigate(int direction, Action<string> select)
    {
        int target = SelectionIndex() + direction;
        if (_busy || target < 0 || target >= _candidates.Count) return;
        string id = _candidates[target].Id;
        select(id);
    }

    private void ConfirmDelete(Action<string> delete)
    {
        int index = SelectionIndex();
        if (!CanAct || index < 0 || _previewId != _candidates[index].Id) return;
        _confirmRestore = false;
        var item = _candidates[index];
        if (item.AppliedToGame || item.ProjectAccepted)
        {
            SetStatus(item.AppliedToGame ? "这张照片已应用到游戏，无法删除。" : "保留长相时会参考这张脸，无法删除。", PanelTone.Attention);
        }
        else if (_confirmDeleteId == item.Id)
        {
            ClearDeleteConfirmation();
            delete(item.Id);
            return;
        }
        else _confirmDeleteId = item.Id;
        UpdateGalleryControls();
    }

    private void ClearDeleteConfirmation()
    {
        if (_confirmDeleteId == null) return;
        _confirmDeleteId = null;
        UpdateGalleryControls();
    }

    private void UpdateGalleryControls()
    {
        if (_candidateInfo is null) return;
        int index = SelectionIndex();
        bool interactive = CanAct;
        bool applied = index >= 0 && _candidates[index].AppliedToGame;
        if (_candidateListError != null) _candidateInfo.text = _candidateListError;
        else if (index >= 0)
        {
            var item = _candidates[index];
            string styleName = item.Style switch { "studio" => "定妆半身照", "match" => "赛场近景照", _ => "候选照片" };
            _candidateInfo.text = $"{index + 1} / {_candidates.Count}　{styleName}"
                + (applied ? "　已应用到游戏" : "");
        }
        else _candidateInfo.text = $"共 {_candidates.Count} 张候选";
        _candidateInfo.style.color = _candidateListError == null ? Color.white : Ink(PanelTone.Error);
        if (_confirmDeleteId != null)
        {
            _candidateInfo.text += "\n再次点击将删除这张候选照片。";
            _candidateInfo.style.color = Ink(PanelTone.Attention);
        }
        if (_originalActive) _candidateInfo.text += "\n游戏当前使用原头像。";
        _referenceBadge!.style.display = index >= 0 && _candidates[index].ProjectAccepted ? DisplayStyle.Flex : DisplayStyle.None;
        _refresh?.SetEnabled(interactive);
        if (_delete != null)
        {
            _delete.text = _confirmDeleteId != null ? "确认删除" : "删除候选";
            _delete.SetEnabled(interactive && index >= 0 && _previewId == _selectionId);
        }
        if (_restore != null)
        {
            _restore.text = _confirmRestore ? "确认恢复原头像" : "恢复游戏原头像";
            _restore.SetEnabled(interactive && _canRestore);
        }
        if (_cancelPreview != null)
        {
            _cancelPreview.text = _confirmRestore ? "取消恢复" : "取消预览";
            _cancelPreview.SetEnabled(interactive && (_confirmRestore || index >= 0));
        }
        _previous?.SetEnabled(interactive && index > 0);
        if (_next is not null)
        {
            _next.text = index < 0 && _candidates.Count > 0 ? "查看第一张" : "下一张";
            _next.SetEnabled(interactive && index + 1 < _candidates.Count);
        }
        _accept?.SetEnabled(interactive && !_confirmRestore && !applied && _previewId != null && _previewId == _selectionId);
    }

    // A game label's resolved font includes FM's CJK fallback glyphs.
    internal static FontDefinition? FindGameFont(VisualElement node, ref int remaining, ref FontDefinition? fallback)
    {
        if (--remaining < 0 || node.worldBound.width <= 0) return null;
        var text = node.TryCast<TextElement>();
        if (text != null && !string.IsNullOrWhiteSpace(text.text))
        {
            var font = text.resolvedStyle.unityFontDefinition;
            if (font is not null && !font.IsEmpty())
            {
                bool inTag = false;
                foreach (char letter in text.text)
                {
                    if (letter == '<') inTag = true;
                    if (!inTag && char.IsLetter(letter))
                    {
                        // A font that the game is already using for a Chinese label takes precedence.
                        if (letter >= '\u3400' && letter <= '\u9fff') return font;
                        fallback ??= font;
                    }
                    if (letter == '>') inTag = false;
                }
            }
        }
        for (int i = 0; remaining > 0 && i < node.hierarchy.childCount; i++)
        {
            var font = FindGameFont(node.hierarchy.ElementAt(i), ref remaining, ref fallback);
            if (font is not null) return font;
        }
        return null;
    }

    private static VisualElement Row(VisualElement parent)
    {
        var row = new VisualElement();
        row.style.flexDirection = FlexDirection.Row;
        row.style.alignItems = Align.Center;
        parent.Add(row);
        return row;
    }

    private static Image Thumbnail(VisualElement parent)
    {
        var image = new Image { scaleMode = ScaleMode.ScaleToFit };
        image.style.width = 52;
        image.style.height = 52;
        image.style.flexShrink = 0;
        image.style.marginRight = 8;
        parent.Add(image);
        return image;
    }

    private static Label Text(VisualElement parent, string value, int size)
    {
        var label = new Label(value) { pickingMode = PickingMode.Ignore, enableRichText = false };
        label.style.color = Color.white;
        label.style.fontSize = size;
        label.style.whiteSpace = WhiteSpace.Normal;
        label.style.marginBottom = 4;
        parent.Add(label);
        return label;
    }

    private Button AddButton(VisualElement parent, string text, Action handler, bool deleteButton = false)
    {
        var owner = _overlay;
        Action guarded = () =>
        {
            if (!ReferenceEquals(_overlay, owner) || owner?.parent == null) return;
            try
            {
                _interacted = true;
                if (!deleteButton) ClearDeleteConfirmation();
                handler();
            }
            catch (Exception error)
            {
                if (ReferenceEquals(_overlay, owner)) SetStatus(text + "失败：" + error.Message, PanelTone.Error);
            }
        };
        var native = (Il2CppSystem.Action)guarded;
        var button = new Button(native) { text = text };
        _clicks.Add((button, guarded, native));
        button.style.height = 34;
        button.style.paddingLeft = 10;
        button.style.paddingRight = 10;
        button.style.color = Color.white;
        button.style.backgroundColor = Surface;
        parent.Add(button);
        return button;
    }

    public void Close()
    {
        var overlay = _overlay;
        _overlay = null;
        _mainCard = null;
        if (_choiceOutside != null) _choiceLayer?.UnregisterCallback<ClickEvent>(_choiceOutside);
        if (_choiceWheel != null) _choiceLayer?.UnregisterCallback<WheelEvent>(_choiceWheel);
        if (_choiceKey != null) _modelSheet?.UnregisterCallback<KeyDownEvent>(_choiceKey, TrickleDown.TrickleDown);
        if (_choiceCancel != null) _modelSheet?.UnregisterCallback<NavigationCancelEvent>(_choiceCancel, TrickleDown.TrickleDown);
        if (_choiceLayout != null) _modelCard?.UnregisterCallback<GeometryChangedEvent>(_choiceLayout);
        _choiceOutside = null;
        _choiceWheel = null;
        _choiceKey = null;
        _choiceCancel = null;
        _choiceLayout = null;
        _modelCard = _choiceLayer = null;
        _providerChoice = _modelChoice = _expandedChoice = _saveModel = null;
        _choiceList = null;
        _choiceRows.Clear();
        _generationSettings = null;
        _generationMode = null;
        _generate = _stop = _resume = _retry = null;
        _jobInfo = _modelDetails = _modelHistory = _catalogNotes = null;
        _jobRow = null;
        _openConfiguration = null;
        _selectedModel = null;
        _allowJob = _lostDraft = false;
        _notices = _modelTitle = "";
        _catalogReadError = null;
        _modelSheet = null;
        _selectGenerationModel = null;
        _catalog = new[] { Manual };
        _providerId = _modelId = null;
        _draftProviderId = _draftModelId = null;
        if (_onOriginal is not null) _originalToggle?.UnregisterCallback<ChangeEvent<bool>>(_onOriginal);
        if (_onPromptResize is not null) _promptArea?.contentViewport.UnregisterCallback<GeometryChangedEvent>(_onPromptResize);
        _onOriginal = null;
        _onPromptResize = null;
        _status = null;
        _redesign = null;
        _preserve = null;
        _referenceHelp = null;
        _hasReference = false;
        _identityMode = "redesign";
        _studio = null;
        _match = null;
        _submit = null;
        _copy = null;
        _import = null;
        _importHint = null;
        _materials = null;
        _settingsChanged = null;
        _originalToggle = null;
        _originalRow = null;
        _originalImage = null;
        _originalName = null;
        _originalHelp = null;
        _originalTexture = null;
        _originalLabel = "";
        _kitImage = null;
        _kitLabel = null;
        _pickKit = _removeKit = _confirmKit = _cancelKit = null;
        _savedKitImage = null;
        _savedKitLabel = "";
        _kitEditable = _kitOverride = _pendingUpload = _pendingRemoval = false;
        _busy = _interacted = false;
        _hasId = false;
        _connected = false;
        _promptArea = null;
        _promptSection = null;
        _prompt = null;
        _kitSummary = null;
        _portrayalSummary = null;
        _candidates = Array.Empty<PanelCandidate>();
        _candidateListError = null;
        _selectionId = null;
        _previewId = null;
        _image = null;
        _candidateInfo = null;
        _referenceBadge = null;
        _previewDetail = null;
        _previous = null;
        _next = null;
        _delete = null;
        _confirmDeleteId = null;
        _refresh = null;
        _cancelPreview = null;
        _accept = null;
        _restore = null;
        _canRestore = _originalActive = _confirmRestore = false;
        try
        {
            foreach (var click in _clicks)
                click.Button.clickable = null;
        }
        finally
        {
            _clicks.Clear();
            if (overlay?.parent != null) overlay.RemoveFromHierarchy();
        }
    }
}
