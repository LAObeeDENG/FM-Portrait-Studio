using System;
using System.Collections.Generic;
using System.IO;
using System.Net.Http;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace Mymod.FM27;

public sealed partial class Plugin
{
    private string? _loadId;
    private CareerLoad? _load;
    private int? _worldScene;
    private string? _loadedPath;
    private string? _activeSave;
    private string _careerMessage = "请等待 FM 载入本地存档。";
    private string _careerState = "unloaded";
    private PanelTone CareerTone => _careerState switch
    {
        "helper_error" or "error" or "retry" => PanelTone.Error,
        "unrecognized" => PanelTone.Attention,
        _ => PanelTone.Normal
    };
    private float _nextCareerCheck;
    private float _pathHintAt = float.PositiveInfinity;
    private Task<NativeClient.Career>? _careerTask;
    private Task? _lastBegin;
    private GamePortraits? _careerScan;
    private bool _connectWhenReady;
    private string? _careerId, _snapshotId, _lastSaveTarget;
    private sealed record SavedFile(string Id, string Load, string Path, long Length, long Written, bool ScanRotations);
    private readonly Queue<SavedFile> _savedFiles = new();
    private Task<string>? _saveReport;
    private float _retrySaveAt;

    internal string? CurrentLoad => _loadId;
    internal bool CareerReady => _careerState == "ready" && _careerId != null && _snapshotId != null;
    internal string? CurrentLocalFile => _lastSaveTarget ?? (_loadedPath ??= _load?.ConfirmedPath());

    internal string ObserveCurrentWorld()
    {
        if (_loadId == null) BeginCareer(null);
        return _loadId!;
    }

    internal void ConfirmSaveWorld()
    {
        if (!CareerLoad.IsWorld()) return;
        int scene = SceneManager.GetActiveScene().handle;
        // FM can enter a newly created world without the load-file UI. A force-save
        // in the same world (including an already bound career) keeps its parent.
        if (_worldScene is int previous && previous != scene) BeginCareer(null);
        _worldScene = scene;
    }

    internal void SavedFileFromGame(string load, FileInfo file, bool scanRotations = false)
    {
        if (load != _loadId) return;
        _lastSaveTarget = file.FullName;
        if (_loadedPath == null && _careerId == null)
        {
            // An actual save from this world can establish its first source
            // even if the game never called the UI's new-game setup handler.
            _loadedPath = file.FullName;
            _nextCareerCheck = 0;
            Log.LogInfo("First confirmed save in current world: " + _loadedPath);
            return;
        }
        // Resolve the actual source before reporting any children saved while
        // it was still being classified. A new load clears this queue.
        if (CareerReady) CareerSave.Baseline(load, file.FullName, written: true);
        _savedFiles.Enqueue(new(Guid.NewGuid().ToString("N"), load, file.FullName, file.Length, file.LastWriteTimeUtc.Ticks, scanRotations));
        PollSavedFiles();
    }

    private void PollSavedFiles()
    {
        if (_careerId == null || _snapshotId == null || !_savedFiles.TryPeek(out var saved) || Time.unscaledTime < _retrySaveAt) return;
        try
        {
            if (_saveReport == null)
            {
                // During a holiday FM can move this exact write into a numbered slot
                // before the helper opens it. Manual saves still require the original path.
                var file = new FileInfo(saved.Path);
                if (saved.ScanRotations || file.Exists && file.Length == saved.Length && file.LastWriteTimeUtc.Ticks == saved.Written)
                {
                    _saveReport = _client.SavedCareer(saved.Load, _careerId, _snapshotId, saved.Path, saved.Id,
                        saved.ScanRotations, saved.Length, saved.Written);
                    return;
                }
                Log.LogWarning("Unreported FM save was replaced: " + saved.Path);
            }
            else
            {
                if (!_saveReport.IsCompleted) return;
                _snapshotId = _saveReport.GetAwaiter().GetResult();
                _loadedPath = saved.Path;
                Log.LogInfo($"Career save confirmed {saved.Id} ({_careerId}, automatic={saved.ScanRotations}), output={saved.Path}");
            }
        }
        catch (Exception error) when (error is HttpRequestException or OperationCanceledException)
        {
            Log.LogWarning("Waiting to report FM save: " + error.Message);
            _saveReport = null;
            _retrySaveAt = Time.unscaledTime + 4;
            return;
        }
        catch (Exception error) { Log.LogWarning("Cannot register FM save: " + error.Message); }
        _saveReport = null;
        _savedFiles.Dequeue();
    }

    internal void BeginCareer(CareerLoad? load)
    {
        CloseWork();
        LeavePage();
        _nextPageCheck = 0;
        _loadId = Guid.NewGuid().ToString("N");
        _load = load;
        _worldScene = null;
        _pathHintAt = float.PositiveInfinity;
        _loadedPath = null;
        _careerId = _snapshotId = _lastSaveTarget = null;
        CareerSave.Reset();
        _savedFiles.Clear();
        _saveReport = null;
        _retrySaveAt = 0;
        _activeSave = null;
        _careerScan = null;
        _careerState = "begin";
        _careerMessage = load == null ? "等待 FM 确认实际载入的存档。" : "正在识别当前生涯…";
        _nextCareerCheck = 0;
        SendBegin();
    }

    private void SendBegin()
    {
        // Keep rapid, consecutive begin requests in game-event order on the server.
        var task = BeginAfter(_lastBegin, _loadId!);
        _lastBegin = _careerTask = task;
    }

    private async Task<NativeClient.Career> BeginAfter(Task? previous, string loadId)
    {
        if (previous != null)
        {
            try { await previous.ConfigureAwait(false); }
            catch { /* An unreachable previous begin cannot keep this load blocked. */ }
        }
        await _helper.EnsureReady().ConfigureAwait(false);
        return await _client.BeginCareer(loadId).ConfigureAwait(false);
    }

    private async Task<NativeClient.Career> CheckService(string loadId)
    {
        await _helper.EnsureReady().ConfigureAwait(false);
        return await _client.CareerStatus(loadId).ConfigureAwait(false);
    }

    private void CheckCareerOnOpen()
    {
        if (_loadId != null && _careerTask == null && _careerState is "ready" or "error" or "unrecognized" or "retry" or "helper_error")
        {
            _activeSave = null;
            _careerTask = CheckService(_loadId);
        }
    }

    private void PollCareer()
    {
        if (_loadId == null)
        {
            if (CareerLoad.IsWorld()) ObserveCurrentWorld();
            return;
        }
        if (_worldScene == null && CareerLoad.IsWorld())
        {
            int scene = SceneManager.GetActiveScene().handle;
            if (scene != _load?.FromScene)
            {
                _worldScene = scene;
                _pathHintAt = Time.unscaledTime + 5;
            }
        }
        CareerSave.Tick(this);
        PollSavedFiles();
        if (_careerState == "reconnecting")
        {
            if (_careerId != null && _snapshotId != null && _savedFiles.Count != 0) return;
            _careerState = "begin";
            SendBegin();
            return;
        }
        if (_loadedPath != null && CareerLoad.IsIntro())
        {
            BeginCareer(null);
            return;
        }
        if (_careerScan != null)
        {
            var result = _careerScan.Tick();
            if (result == null) return;
            _careerScan = null;
            if (_careerState == "refreshing")
                _careerTask = _client.CareerRefreshed(_loadId, result.Succeeded, result.Message);
            else if (!result.Succeeded)
                Log.LogWarning("Inactive career portrait refresh: " + result.Message);
            return;
        }

        if (_careerTask != null)
        {
            if (!_careerTask.IsCompleted) return;
            var completed = _careerTask;
            _careerTask = null;
            try
            {
                var response = completed.GetAwaiter().GetResult();
                if (response.RestartRequired)
                {
                    _activeSave = null;
                    _careerState = "reconnecting";
                    return;
                }
                bool changed = _careerState != response.Status;
                _careerState = response.Status;
                _careerMessage = _careerState == "loading" && _loadedPath == null
                    ? _load == null
                        ? "正在等候 FM 确认当前存档。新生涯保存后会自动连接。"
                        : "正在识别当前生涯…"
                    : response.Message;
                _activeSave = _careerState == "ready" ? response.SaveContext : null;
                if (_careerState == "ready")
                {
                    _careerId = response.CareerId;
                    _snapshotId = response.SnapshotId;
                    if (CurrentLocalFile is string local) CareerSave.Baseline(_loadId, local);
                }
                if (changed) Log.LogInfo($"Career {_loadId} {_careerState} ({_activeSave}): {_careerMessage}");
                bool clearUnknown = _careerState == "loading" && _load == null;
                if (_careerState == "refreshing" || (changed && (_careerState is "unrecognized" or "error" || clearUnknown)))
                {
                    try
                    {
                        if (response.Targets.Length > 0)
                            _careerScan = new GamePortraits(response.GraphicsDir, response.Targets, reloadPanels: !clearUnknown);
                    }
                    catch (Exception error)
                    {
                        if (_careerState == "refreshing") _careerTask = _client.CareerRefreshed(_loadId, false, error.Message);
                        else Log.LogWarning("Cannot clear inactive career portraits: " + error.Message);
                    }
                }
                _nextCareerCheck = Time.unscaledTime + 1;
            }
            catch (Exception error)
            {
                _activeSave = null;
                _careerMessage = "正在等候本地后台：" + error.Message;
                _careerState = _helper.Verified ? "retry" : "helper_error";
                _nextCareerCheck = Time.unscaledTime + 4;
            }
            if (_connectWhenReady)
            {
                _panel.SetStatus(_careerMessage, CareerTone);
                _panel.ShowRetry(_careerState is "retry" or "helper_error" or "error");
            }
            return;
        }

        if (Time.unscaledTime < _nextCareerCheck) return;
        if (_careerState == "loading" && (_load != null || _loadedPath != null))
        {
            _nextCareerCheck = Time.unscaledTime + 0.5f;
            _loadedPath ??= _load?.ConfirmedPath(_client, _loadId);
            if (_loadedPath != null)
            {
                Log.LogInfo("Confirmed loaded save: " + _loadedPath);
                _careerTask = _client.ResolveCareer(_loadId, _loadedPath, Path.GetFileName(_loadedPath));
            }
            else if (Time.unscaledTime >= _pathHintAt)
            {
                _pathHintAt = float.PositiveInfinity;
                _careerMessage = "未确认存档路径，请从“浏览”载入或另存副本。";
                if (_connectWhenReady) _panel.SetStatus(_careerMessage, PanelTone.Attention);
                Log.LogInfo($"Career {_loadId}: waiting for a confirmed local path.");
            }
        }
        else if (_careerState == "retry")
            _careerTask = CheckService(_loadId);
        else if (_careerState == "resolving")
            _careerTask = _client.CareerStatus(_loadId);
    }
}
