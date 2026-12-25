// Local FM27 prototype. UI lookup and profile-binding techniques adapted from
// Rob Macrae's RegenerateFM, commit 6a0a4f57, GPL-3.0-or-later. Modified 2026-11-30.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using BepInEx;
using BepInEx.Configuration;
using BepInEx.Unity.IL2CPP;
using Il2CppInterop.Runtime;
using SI.Bindable;
using SI.Core;
using SI.UI;
using UnityEngine;
using UnityEngine.UIElements;

namespace Mymod.FM27;

[BepInPlugin("local.mymod.fm27", "Mymod FM27 Portrait Panel", "0.7.7")]
public sealed partial class Plugin : BasePlugin
{
    internal static Plugin? Instance;
    private readonly PortraitSettingsPanel _panel = new();
    private readonly NativeClient _client = new();
    private NativeHelper _helper = null!;
    private string? _viewId;
    private NativeClient.Context? _context;
    private (PlayerTeamReader? Kit, PersonFlagReader? Flag, Action Send)? _pendingProfile;
    private Task<NativeClient.Context>? _connectTask;
    private Task<NativeClient.Brief>? _prepareTask;
    private NativeClient.Brief? _brief;
    private Task<NativeClient.Portraits>? _listTask;
    private Task<NativeClient.Imported>? _importTask;
    private sealed record CandidateDeletion(NativeClient.Context Context, string Id, int Index, Task<NativeClient.Portraits> Result);
    private CandidateDeletion? _deletion;
    private Task<byte[]>? _imageTask;
    private string? _imageId;
    private Texture2D? _texture;
    private NativeClient.Portraits? _portraits;
    // Applying is a player-bound transaction and must finish even if its panel closes.
    private Task<NativeClient.Applied>? _applyTask;
    private NativeClient.Context? _applyingContext;
    private NativeClient.Applied? _refreshing;
    private GamePortraits? _adoptScan;
    private Task? _reportTask;
    private NativeClient.Context? _reportingContext;
    private string? _preparingStyle;
    private UIDocument? _document;
    private (string? Name, string? Id)? _openIdentity, _lastObserved;
    private Button? _button;
    private Action? _openManaged;
    private Il2CppSystem.Action? _openNative;
    private bool _reportedError;
    private float _nextTick, _nextPageCheck;
    private VisualElement? _observedHeader;
    private EventCallback<DetachFromPanelEvent>? _headerDetached;
    private Task? _deferredResult;
    private ConfigEntry<string>? _evidencePath;
    private ConfigEntry<int>? _panelWidth;
    private ConfigEntry<int>? _panelHeight;
    private ConfigEntry<int>? _promptHeight;
    private static readonly Regex Tags = new("<[^>]*>|\u200b", RegexOptions.Compiled);

    public override void Load()
    {
        Instance = this;
        _evidencePath = Config.Bind("Diagnostics", "EvidenceFile", "", "Optional absolute JSONL file under the local project for observed profile/panel events.");
        var project = Config.Bind("Helper", "ProjectRoot", "", "Optional absolute project directory containing run.py.");
        var python = Config.Bind("Helper", "PythonExecutable", "", "Optional absolute path to the project Python interpreter.");
        _helper = _client.Helper(NativeHelper.ProjectRoot(project.Value, _evidencePath.Value), python.Value);
        _panelWidth = Config.Bind("Panel", "Width", 744, new ConfigDescription("Panel width; reloaded each time the panel opens.", new AcceptableValueRange<int>(620, 1200)));
        _panelHeight = Config.Bind("Panel", "Height", 704, new ConfigDescription("Panel height; reloaded each time the panel opens.", new AcceptableValueRange<int>(480, 1000)));
        _promptHeight = Config.Bind("Panel", "PromptHeight", 176, new ConfigDescription("Inner description height; reloaded each time the panel opens.", new AcceptableValueRange<int>(120, 400)));
        AddComponent<ProfileWatcher>();
        HairModelReader.Install();
        CareerLoad.Install();
        CareerSave.Install();
        InstallPortraitMenu();
        Log.LogInfo("Mymod native player-page menu loaded.");
    }

    public sealed class ProfileWatcher : MonoBehaviour
    {
        public ProfileWatcher(IntPtr pointer) : base(pointer) { }
        public void Update() => Instance?.TickWhenReady();
        public void OnApplicationQuit() => Instance?.EndGameSession();
    }

    private void TickWhenReady()
    {
        float now = Time.unscaledTime;
        var ready = ReadyPanelResult();
        if (now < _nextTick && (ready == null || ready == _deferredResult)) return;
        _nextTick = now + 0.25f;
        Tick(ready != null);
        // A refreshing or unbound header can defer a result. Retry it at the normal rate.
        _deferredResult = ready != null && ready == ReadyPanelResult() ? ready : null;
    }

    private Task? ReadyPanelResult()
    {
        if (_viewId == null) return null;
        if (_connectWhenReady && _careerTask?.IsCompleted == true) return _careerTask;
        if (_connectTask?.IsCompleted == true) return _connectTask;
        if (_kitTask?.IsCompleted == true) return _kitTask;
        if (_deletion?.Result.IsCompleted == true) return _deletion.Result;
        if (_importTask?.IsCompleted == true) return _importTask;
        if (_importTask == null && _listTask?.IsCompleted == true) return _listTask;
        if (_imageTask?.IsCompleted == true) return _imageTask;
        if (_prepareTask?.IsCompleted == true) return _prepareTask;
        return null;
    }

    internal VisualElement? Root()
    {
        var root = _document == null ? null : _document.rootVisualElement;
        if (root != null) return root;
        _document = null;
        foreach (var document in Resources.FindObjectsOfTypeAll<UIDocument>())
        {
            if (document.name is not ("MainUIDocument" or "PanelManager")) continue;
            root = document.rootVisualElement;
            if (root == null) continue;
            _document = document;
            return root;
        }
        return null;
    }

    // Wake the page check on navigation, without watching every element in the game.
    private void WatchHeader(VisualElement? header)
    {
        if (_observedHeader?.Pointer == header?.Pointer) return;
        _headerDetached ??= (Action<DetachFromPanelEvent>)(_ => _nextPageCheck = _nextTick = 0);
        _observedHeader?.UnregisterCallback<DetachFromPanelEvent>(_headerDetached);
        _observedHeader = header;
        header?.RegisterCallback<DetachFromPanelEvent>(_headerDetached);
    }

    private void LeavePage()
    {
        WatchHeader(null);
        ResetPortraitMenu();
        DetachButton();
        PlayerPage.Reset();
        _lastObserved = null;
    }

    private void Tick(bool completed)
    {
        try
        {
            PollCareer();
            PollApplication();
            float now = Time.unscaledTime;
            if (!_panel.IsOpen && !completed && now < _nextPageCheck) return;
            var root = Root();
            var page = PlayerPage.Resolve(root, polling: !completed && !_panel.IsOpen);
            if (root == null || page == null)
            {
                if (_connectWhenReady && _careerState == "refreshing" && _panel.IsOpen) return;
                if (_openIdentity != null) CloseWork();
                LeavePage();
                _nextPageCheck = now + 0.5f;
                return;
            }
            var header = page.Header;
            WatchHeader(header);
            var identity = page.Identity;
            var (name, id) = identity;
            // ReloadPanels briefly unbinds the same player's header while a service
            // reconnect is refreshing resources. Keep this disconnected panel until
            // there is an actual identity to compare; no backend action runs here.
            if (_connectWhenReady && _careerState == "refreshing" && _panel.IsOpen &&
                (string.IsNullOrWhiteSpace(id) || string.IsNullOrWhiteSpace(name))) return;
            if (_lastObserved != identity)
            {
                _lastObserved = identity;
                Evidence("profile_observed", name, id);
            }
            if (_openIdentity != null && _openIdentity != identity)
            {
                CloseWork();
                Evidence("panel_closed_profile_changed", name, id);
            }
            if (_openIdentity != null && !_panel.IsOpen)
            {
                CloseWork();
                Evidence("panel_closed", name, id);
            }
            PollBackend(root, page, name, id);
            if (UpdatePortraitMenu(root, page.MenuHeader, name, id)) return;
            if (_button?.parent?.Pointer == header.Pointer || ProfileReader.Named(header, "mymod-generate-portrait") != null) return;
            DetachButton();
            _openManaged = OpenCurrent;
            _openNative = (Il2CppSystem.Action)_openManaged;
            _button = new Button(_openNative) { name = "mymod-generate-portrait", text = "生成头像", focusable = false };
            _button.style.position = Position.Absolute;
            _button.style.right = 20;
            _button.style.bottom = 8;
            _button.style.width = 132;
            _button.style.height = 34;
            _button.style.fontSize = 16;
            _button.style.color = Color.white;
            _button.style.backgroundColor = new Color(0.15f, 0.40f, 0.30f, 1f);
            foreach (var element in Elements(header))
            {
                var text = element.TryCast<TextElement>();
                if (text == null || string.IsNullOrWhiteSpace(text.text)) continue;
                var font = text.resolvedStyle.unityFontDefinition;
                if (font is not null && !font.IsEmpty()) { _button.style.unityFontDefinition = new StyleFontDefinition(font); break; }
            }
            header.Add(_button);
            _button.BringToFront();
            Evidence("menu_added", name, id);
        }
        catch (Exception error)
        {
            if (!_reportedError) { Log.LogError("Mymod profile UI: " + error); _reportedError = true; }
        }
    }

    private void OpenCurrent()
    {
        try
        {
            var root = Root();
            var page = PlayerPage.Resolve(root);
            if (root == null || page == null) return;
            var identity = page.Identity;
            var (name, id) = identity;
            CloseWork();
            Config.Reload();
            _panel.Width = _panelWidth!.Value;
            _panel.Height = _panelHeight!.Value;
            _panel.PromptHeight = _promptHeight!.Value;
            string viewId = Guid.NewGuid().ToString("N");
            // The reference flag is enabled only after a verified backend lookup;
            // an arbitrary existing game portrait is not an accepted project image.
            _panel.Open(root, name ?? "未读到姓名", id, false,
                (style, identityMode, useOriginal) => PrepareCurrent(viewId, style, identityMode, useOriginal),
                RefreshCandidates, SelectCandidate, DeleteCandidate, ChangePortrait, () => ChangePortrait(null), () => SelectImageFile(false),
                text => GUIUtility.systemCopyBuffer = text,
                CancelPreview, () => ExportMaterials(viewId), () => SelectImageFile(true), () => ChangeKit(false), DiscardPendingKit,
                () => ChangeKit(true), ClearBrief, SelectGenerationModel,
                () => GenerateCurrent(viewId), ControlGeneration,
                _helper.OpenConfiguration, OpenCurrent);
            _openIdentity = identity;
            _viewId = viewId;
            Evidence("panel_opened", name, id);
            if (id == null)
            {
                var portrait = PlayerPage.HeaderPortrait(page.Header);
                var remapper = ProfileReader.Named(page.Header, "PlayerReportHeaderRemapper");
                Log.LogInfo($"Missing profile ID: header={page.Header.name}, remapper={remapper != null}, " +
                    $"portrait={portrait?.m_imageAddressableID ?? "missing"}");
            }
            if (string.IsNullOrWhiteSpace(id) || string.IsNullOrWhiteSpace(name))
                _panel.SetStatus(string.IsNullOrWhiteSpace(id) ? "未读到球员 ID，请重开资料页。" : "未读到球员姓名，请重开资料页。", PanelTone.Attention);
            else
            {
                _connectWhenReady = true;
                _panel.SetStatus(_careerMessage, CareerTone);
                CheckCareerOnOpen();
            }
        }
        catch (Exception error) { Log.LogError("Cannot open portrait panel: " + error); }
    }

    private void WithProfile(PlayerPage page, string id, bool conflict, Dictionary<string, object?> profile, Action send)
    {
        var kit = PlayerTeamReader.Begin(page, id, profile);
        var flag = conflict || profile.ContainsKey("portrait_target_id") ? null : PersonFlagReader.Begin(page, id);
        if (kit == null && flag == null) send();
        else _pendingProfile = (kit, flag, () => { flag?.Apply(id, profile); send(); });
    }

    private void PrepareCurrent(string viewId, string style, string identityMode, bool useOriginal)
    {
        RequireIdle();
        var context = _context!;
        var (root, page) = CurrentPage(context, viewId);
        string provider = _providerId ?? throw new InvalidOperationException("请先选择服务商和模型。");
        string model = _modelId ?? throw new InvalidOperationException("请先选择生图模型。");
        if (useOriginal && (identityMode != "redesign" || _original == null))
            throw new InvalidOperationException("本次无法使用该球员的原始3D头像。");
        var portrait = page.FindPortrait(context.PlayerId);
        var profile = ProfileReader.Read(root, page, context.PlayerId, portrait);
        var original = useOriginal ? _original : null;
        var png = original?.Png(portrait.Image, context.PlayerId);
        Evidence("settings_selected", context.Name, context.PlayerId, style);
        _preparingStyle = style;
        WithProfile(page, context.PlayerId, portrait.Conflict, profile, () => _prepareTask = _client.Prepare(context, profile, style, identityMode,
            original?.ResourceId, png, provider, model));
        _panel.SetBusy(true);
    }

    private bool IsCurrentPortraitPage(VisualElement root, VisualElement header, string name, string id)
    {
        if (Root()?.Pointer != root.Pointer) return false;
        var page = PlayerPage.Resolve(root);
        return page != null && page.MenuHeader.Pointer == header.Pointer && page.Identity == (name, id);
    }

    private (VisualElement Root, PlayerPage Page) CurrentPage(NativeClient.Context context, string viewId)
    {
        var root = Root();
        var page = PlayerPage.Resolve(root);
        if (_viewId != viewId || context.ViewId != viewId || root == null || page == null ||
            _activeSave != context.SaveContext || page.Identity != (context.Name, context.PlayerId))
            throw new InvalidOperationException("当前人物或存档上下文已变化，请重新打开面板。");
        return (root, page);
    }

    private void CheckPortraitTarget(NativeClient.Context context, PlayerPage page)
    {
        if (context.PortraitTarget == null)
            throw new InvalidOperationException("未识别头像，请重新打开球员资料页。");
        // A late UI binding can disagree with the mapping retained by the backend.
        var portrait = page.FindPortrait(context.PlayerId);
        if (portrait.ConflictsWith(context.PortraitTarget == "r-" + context.PlayerId))
            throw new InvalidOperationException("头像信息不一致，请重新打开球员资料页。");
    }

    // Only Update touches Unity UI. Reopening or changing player drops the old
    // view's task handles, so delayed responses cannot populate a different view.
    private void PollBackend(VisualElement root, PlayerPage page, string? name, string? id)
    {
        PollDeletion();
        PollCleanupDecision();
        if (!_panel.IsOpen) return;
        if (_connectWhenReady && _activeSave is string save && _loadId is string loadId &&
            _viewId is string viewId && name != null && id != null)
        {
            _connectWhenReady = false;
            _panel.SetStatus("正在连接本地后台。");
            Dictionary<string, object?> profile;
            PortraitSelection<SI.UI.Image> portrait = default;
            try
            {
                portrait = page.FindPortrait(id);
                profile = ProfileReader.Read(root, page, id, portrait);
            }
            catch (Exception error)
            {
                Log.LogWarning("Profile details unavailable: " + error);
                profile = new Dictionary<string, object?>();
            }
            ReadOriginal(portrait.Image, id);
            WithProfile(page, id, portrait.Conflict, profile, () => _connectTask = _client.Connect(viewId, name, id, loadId, save, profile));
        }
        if (_pendingProfile is { } pending && pending.Kit?.Ready() != false && pending.Flag?.Ready != false)
        {
            _pendingProfile = null;
            pending.Kit?.Dispose();
            pending.Flag?.Dispose();
            pending.Send();
        }
        if (_connectTask?.IsCompleted == true)
        {
            var task = _connectTask;
            _connectTask = null;
            try
            {
                var context = task.GetAwaiter().GetResult();
                if (context.ViewId != _viewId) return;
                _context = context;
                _panel.SetPortraitTarget(context.PortraitTarget);
                _panel.SetConnected(true);
                _panel.SetStatus("");
                Evidence("backend_connected", name, id);
                if (context.PortraitTarget == null)
                    Log.LogInfo($"Missing portrait mapping: id={context.PlayerId}, scope={page.Scope.name}, header={page.Header.name}");
                _kitTask = _client.Assets(context);
                // Ignore any older settings response still in flight from the unbound view.
                _catalogTask = null;
                SetGenerationCatalog(context.Catalog);
                RefreshCandidates();
                CheckCareerCleanup();
            }
            catch (Exception error) { _panel.SetStatus("连接失败：" + error.Message, PanelTone.Error); _panel.ShowRetry(true); }
        }
        if (_prepareTask?.IsCompleted == true)
        {
            var task = _prepareTask;
            _prepareTask = null;
            try
            {
                var brief = task.GetAwaiter().GetResult();
                _context = _context! with { PortraitTarget = brief.PortraitTarget };
                _panel.SetPortraitTarget(brief.PortraitTarget);
                _panel.SetPrompt(brief.Text, brief.KitSummary, brief.PortrayalSummary);
                _brief = brief;
                _kitTask = _client.Assets(_context);
                _panel.SetStatus("");
                Evidence("prompt_prepared", name, id, _preparingStyle);
            }
            catch (Exception error) { _panel.SetStatus("准备描述失败：" + error.Message, PanelTone.Error); }
            finally { DisplayGeneration(); _panel.SetBusy(Busy); }
        }
        if (_importTask == null && _listTask?.IsCompleted == true)
        {
            var task = _listTask; _listTask = null;
            bool predatesResult = _listPredatesResult;
            _listPredatesResult = false;
            try { ShowPortraits(task.GetAwaiter().GetResult(), predatesResult); }
            catch (Exception error)
            {
                if (predatesResult && _resultCandidateId != null) RefreshCandidates();
                else _panel.SetCandidateListError("读取候选失败：" + error.Message);
                Log.LogWarning("Read candidate list: " + error);
            }
            finally { _panel.SetBusy(Busy); }
        }
        if (_importTask?.IsCompleted == true)
        {
            var task = _importTask; _importTask = null;
            try
            {
                var result = task.GetAwaiter().GetResult();
                // The import returns a list after committing the new candidates.
                // An older GET must not overwrite it when it eventually arrives.
                _listTask = null;
                _listPredatesResult = false;
                ShowPortraits(result.Portraits, mayPredateResult: true);
                _panel.SetStatus("已导入 " + result.Count + " 张。" + string.Join("；", result.Errors),
                    result.Errors.Length == 0 ? PanelTone.Normal : result.Count == 0 ? PanelTone.Error : PanelTone.Attention);
                Evidence("candidates_imported", name, id);
            }
            catch (Exception error)
            {
                if (_resultCandidateId != null)
                {
                    _listPredatesResult = _listTask != null;
                    RefreshCandidates();
                }
                _panel.SetStatus("导入失败：" + error.Message, PanelTone.Error);
            }
            finally { _panel.SetBusy(Busy); }
        }
        if (_imageTask?.IsCompleted == true)
        {
            var task = _imageTask; _imageTask = null;
            try
            {
                var bytes = task.GetAwaiter().GetResult();
                _texture = DecodeImage(bytes);
                _panel.SetPreview(_texture, _imageId, "");
                Evidence("candidate_previewed", name, id, _imageId);
            }
            catch (Exception error)
            {
                ReleaseTexture();
                _panel.SetPreview(null, _imageId, "预览失败：" + error.Message, PanelTone.Error);
            }
        }
        PollMaterials();
        PollGeneration();
        OfferCareerCleanup(root);
    }

    private void RequireIdle()
    {
        if (_context == null) throw new InvalidOperationException("请先连接本地后台。");
        if (Busy)
            throw new InvalidOperationException("上一项操作正在完成，请稍候。");
    }

    private void RefreshCandidates()
    {
        if (_context == null) throw new InvalidOperationException("请先连接本地后台。");
        if (_listTask != null) return;
        _panel.SetBusy(true);
        if (_deletion?.Context.PlayerKey != _context.PlayerKey) _listTask = _client.List(_context);
    }

    private void ShowPortraits(NativeClient.Portraits portraits, bool mayPredateResult, int? neighborIndex = null)
    {
        var completed = _resultCandidateId;
        var items = portraits.Candidates;
        var selected = completed != null ? items.FirstOrDefault(c => c.Id == completed)
            : items.Length == 0 ? null : items[Math.Min(neighborIndex ?? items.Length - 1, items.Length - 1)];
        if (completed != null && selected == null && mayPredateResult)
        {
            RefreshCandidates();
            return;
        }
        _resultCandidateId = null;
        _portraits = portraits;
        _panel.SetReferenceAvailable(portraits.HasReference);
        _panel.SetCandidates(portraits.Candidates, portraits.CanRestoreOriginal, portraits.OriginalActive);
        if (completed != null && selected == null) _panel.SetCandidateListError("照片已生成，请刷新候选。");
        if (selected == null) CancelPreview();
        else SelectCandidate(selected.Id);
    }

    private void SelectCandidate(string id)
    {
        if (_portraits == null || !_portraits.Candidates.Any(c => c.Id == id)) throw new InvalidOperationException("候选不属于当前人物。");
        if (_imageId == id && (_imageTask != null || _texture != null)) return;
        _imageId = id;
        _panel.SetPreview(null, id, "正在读取候选头像…");
        ReleaseTexture();
        _imageTask = _client.Image(id);
    }

    private void CancelPreview()
    {
        _imageTask = null;
        _imageId = null;
        ReleaseTexture();
    }

    private void DeleteCandidate(string id)
    {
        RequireIdle();
        var context = _context!;
        CurrentPage(context, _viewId!);
        if (CommandInFlight) throw new InvalidOperationException("请等待当前生成操作完成。");
        var items = _portraits!.Candidates;
        int index = Array.FindIndex(items, item => item.Id == id);
        if (_imageId != id || _texture == null || _imageTask != null || index < 0 ||
            items[index].AppliedToGame || items[index].ProjectAccepted)
            throw new InvalidOperationException("当前候选已变化，请刷新后重新确认。");
        _deletion = new(context, id, index, _client.DeleteCandidate(context, id));
        _panel.SetBusy(true);
        _panel.SetStatus("正在删除候选照片…");
    }

    private void PollDeletion()
    {
        if (_deletion is not { Result.IsCompleted: true } deletion) return;
        _deletion = null;
        bool sameView = _panel.IsOpen && _viewId == deletion.Context.ViewId;
        try
        {
            var result = deletion.Result.GetAwaiter().GetResult();
            Evidence("candidate_deleted", deletion.Context.Name, deletion.Context.PlayerId, deletion.Id);
            if (sameView)
            {
                ShowPortraits(result, mayPredateResult: false, neighborIndex: deletion.Index);
                _panel.SetStatus("已删除候选。");
                // The terminal job stays in history; fetch its updated candidate link and message.
                _jobTask = null;
                _jobKnown = false;
                _nextJob = 0;
                DisplayGeneration();
            }
        }
        catch (Exception error)
        {
            if (sameView)
            {
                _panel.SetStatus("删除未确认：" + error.Message, PanelTone.Error);
                RefreshCandidates();
            }
            Log.LogWarning("Delete candidate: " + error.Message);
        }
        // A reopened view of the same person needs its own list after the mutation.
        if (!sameView && _panel.IsOpen && _context?.PlayerKey == deletion.Context.PlayerKey) RefreshCandidates();
        if (_panel.IsOpen) _panel.SetBusy(Busy);
    }

    private void ChangePortrait(string? candidateId)
    {
        RequireIdle();
        var context = _context!;
        var page = CurrentPage(context, _viewId!).Page;
        if (candidateId == null)
        {
            if (_portraits?.CanRestoreOriginal != true) throw new InvalidOperationException("当前球员没有可撤下的项目头像。");
        }
        else if (_texture == null || _imageId != candidateId || _imageTask != null ||
            _portraits?.Candidates.Any(c => c.Id == candidateId) != true)
            throw new InvalidOperationException("请先完整预览当前候选。");
        if (candidateId != null) CheckPortraitTarget(context, page);
        _panel.SetBusy(true);
        _panel.SetStatus(candidateId == null ? "正在恢复原头像…" : "正在采用照片…");
        _applyingContext = context;
        _applyTask = _client.ChangePortrait(context, candidateId);
    }

    private void PollApplication()
    {
        if (_applyTask?.IsCompleted == true)
        {
            var task = _applyTask; _applyTask = null;
            try
            {
                _refreshing = task.GetAwaiter().GetResult();
                if (_refreshing.Context.LoadId != _loadId)
                    throw new InvalidOperationException("生涯已切换，此前的头像操作已停止刷新。");
                if (_viewId == _refreshing.Context.ViewId && _refreshing.CandidateId != null)
                {
                    _context = _refreshing.Context with { PortraitTarget = _refreshing.TargetId };
                    _panel.SetPortraitTarget(_refreshing.TargetId);
                }
                _adoptScan = new GamePortraits(_refreshing.GraphicsDir,
                    new[] { new GamePortraits.Target(_refreshing.TargetId, _refreshing.CandidateId != null) });
                if (_viewId == _refreshing.Context.ViewId) _panel.SetStatus("正在刷新游戏头像…");
            }
            catch (Exception error)
            {
                if (_viewId == _applyingContext?.ViewId)
                {
                    _panel.SetStatus("更新头像失败：" + error.Message, PanelTone.Error);
                    _panel.SetBusy(false);
                }
                if (_refreshing != null)
                {
                    _reportingContext = _refreshing.Context;
                    _reportTask = _client.RecordRefresh(_refreshing, false, error.Message);
                }
                else if (_applyingContext != null && _viewId != _applyingContext.ViewId)
                    _ = _client.Release(_applyingContext.ViewId);
                _refreshing = null;
                Log.LogError("Apply portrait: " + error);
            }
            finally { _applyingContext = null; }
        }
        var refreshed = _refreshing != null && _refreshing.Context.LoadId != _loadId
            ? new GamePortraits.RefreshResult(false, "生涯已切换，已终止此前的头像刷新。") : _adoptScan?.Tick();
        if (refreshed != null && _refreshing != null)
        {
            _adoptScan = null;
            var applied = _refreshing; _refreshing = null;
            _reportingContext = applied.Context;
            _reportTask = _client.RecordRefresh(applied, refreshed.Succeeded, refreshed.Message);
            if (_viewId == applied.Context.ViewId) _panel.SetStatus(refreshed.Message, refreshed.Succeeded ? PanelTone.Normal : PanelTone.Error);
            Evidence(refreshed.Succeeded ? "portrait_refreshed" : "portrait_refresh_failed", applied.Context.Name,
                applied.TargetId, applied.CandidateId ?? "original:" + applied.OperationId);
        }
        if (_reportTask?.IsCompleted == true)
        {
            var task = _reportTask; _reportTask = null;
            try
            {
                task.GetAwaiter().GetResult();
                if (_panel.IsOpen && _context != null && _viewId == _reportingContext?.ViewId) RefreshCandidates();
            }
            catch (Exception error)
            {
                Log.LogError("Record refresh: " + error);
                if (_viewId == _reportingContext?.ViewId)
                {
                    _panel.SetStatus("头像刷新回执未确认：" + error.Message, PanelTone.Error);
                    _panel.SetBusy(false);
                }
            }
            finally
            {
                if (_reportingContext != null && _viewId != _reportingContext.ViewId)
                    _ = _client.Release(_reportingContext.ViewId);
                _reportingContext = null;
            }
        }
    }

    private void ReleaseTexture()
    {
        if (_texture != null) UnityEngine.Object.Destroy(_texture);
        _texture = null;
    }

    private void CloseWork(bool releaseView = true)
    {
        _connectWhenReady = false;
        // A detached application still needs its view for the final refresh report.
        if (releaseView && _viewId != null && _viewId != _applyingContext?.ViewId &&
            _viewId != _refreshing?.Context.ViewId && _viewId != _reportingContext?.ViewId)
            _ = _client.Release(_viewId, _deletion?.Context.ViewId == _viewId ? _deletion.Result :
                CommandInFlight ? _jobTask : _connectTask);
        _pendingProfile?.Kit?.Dispose();
        _pendingProfile?.Flag?.Dispose();
        _pendingProfile = null;
        ResetCareerCleanup();
        _panel.Close();
        CloseMaterials();
        _openIdentity = null;
        _viewId = null;
        _context = null;
        _connectTask = null;
        _prepareTask = null;
        _brief = null;
        CloseGeneration();
        _listTask = null;
        _importTask = null;
        _portraits = null;
        CancelPreview();
    }

    private void EndGameSession()
    {
        Task? connecting = (Task?)_deletion?.Result ?? (CommandInFlight ? _jobTask : (Task?)_connectTask ?? _detachedCommand);
        try { CloseWork(releaseView: false); }
        finally
        {
            // Normal quit gets a short window to release the session. An offline
            // service or a killed process must not prevent FM from closing.
            try { if (_helper.Verified) _client.Release(null, connecting).Wait(TimeSpan.FromMilliseconds(350)); }
            finally { _helper.End(); }
        }
    }

    private void DetachButton()
    {
        if (_button != null)
        {
            _button.clickable = null;
            _button.RemoveFromHierarchy();
        }
        _button = null; _openNative = null; _openManaged = null;
    }

    internal void Evidence(string kind, string? name, string? id, string? style = null)
    {
        string line = JsonSerializer.Serialize(new { utc = System.DateTime.UtcNow, kind, name, player_id = id, style,
                                                     game_version = "FM27", save_context = _activeSave });
        Log.LogInfo(line);
        try
        {
            if (!string.IsNullOrWhiteSpace(_evidencePath?.Value))
                File.AppendAllText(_evidencePath.Value, line + Environment.NewLine);
        }
        catch (Exception error) { Log.LogWarning("Could not write evidence file: " + error.Message); }
    }

    internal static IEnumerable<VisualElement> Elements(VisualElement node)
    {
        // Reverse push preserves UI order without allocating an iterator for every child.
        var pending = new Stack<VisualElement>();
        pending.Push(node);
        while (pending.TryPop(out var current))
        {
            yield return current;
            var children = current.hierarchy;
            for (int i = children.childCount - 1; i >= 0; i--)
                pending.Push(children.ElementAt(i));
        }
    }

    internal static string? BoundName(VisualElement element)
    {
        var text = element.TryCast<SIText>();
        if (text == null || text.worldBound.width <= 0) return null;
        string value = text.text;
        if (string.IsNullOrWhiteSpace(value)) return null;
        var binding = text.m_textBinding;
        if (binding.Kind != BindingMethodKind.Direct ||
            !string.Equals(binding.Direct?.Path.ToString(), "person.Name", StringComparison.OrdinalIgnoreCase)) return null;
        return WebUtility.HtmlDecode(Tags.Replace(value, "")).Trim();
    }

    internal static string? BoundId(VisualElement element)
    {
        var remapper = element.TryCast<BindingRemapper>();
        var mappings = remapper?.Mappings;
        if (remapper == null || mappings == null) return null;
        foreach (var mapping in mappings)
        {
            string path = mapping.to ?? "";
            if (!string.Equals(mapping.from, "objectID", StringComparison.OrdinalIgnoreCase) ||
                !(path.Equals("person.UniqueId", StringComparison.OrdinalIgnoreCase) ||
                  path.EndsWith(".person.UniqueId", StringComparison.OrdinalIgnoreCase))) continue;
            var view = remapper.TryCast<IBindableComponent>()?.GetView();
            if (view == null || !GameSubsystems.TryGet<Bindings>(out var bindings) || bindings == null) continue;
            var key = view.Key;
            if (!bindings.TryGetNode(ref key, out var node) || node == null) continue;
            for (var child = node.FirstChild; child != null; child = child.NextSibling)
            {
                if (!string.Equals(child.Name, "objectID", StringComparison.OrdinalIgnoreCase)) continue;
                var value = child.Value;
                if (value != null && !value.IsNull && PlayerId.Parse(value.AsString()) is string id) return id;
                if (child.Alias.IsValid() && PlayerPage.PersonUid(bindings, child) is {} uid &&
                    PlayerId.Parse(uid.Value?.AsString()) is string sourceId) return sourceId;
            }
        }
        return null;
    }

    internal static string? VisibleId(VisualElement header)
    {
        foreach (var element in Elements(header))
        {
            var text = element.TryCast<TextElement>();
            if (text == null || !element.visible || element.worldBound.width <= 0) continue;
            if (PlayerId.FromLabel(Tags.Replace(text.text ?? "", "")) is string id) return id;
        }
        return null;
    }
}
