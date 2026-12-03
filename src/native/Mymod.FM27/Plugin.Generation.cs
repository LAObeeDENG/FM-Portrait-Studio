using System;
using System.Linq;
using System.Threading.Tasks;
using UnityEngine;

namespace Mymod.FM27;

public sealed partial class Plugin
{
    private string? _providerId, _modelId;
    private NativeClient.GenerationCatalog? _catalog;
    private Task<NativeClient.GenerationCatalog>? _catalogTask;
    private NativeClient.Job? _job;
    private Task<NativeClient.Job?>? _jobTask, _detachedCommand;
    private enum JobAction { Submit, Stop, Resume }
    private sealed record JobCommand(string RequestId, JobAction Action, string? Error = null)
    {
        public bool ConfirmedBy(NativeClient.Job? job) => job != null && job.RequestId == RequestId && (Action switch
        {
            JobAction.Stop => !job.Running,
            JobAction.Resume => job.Status != "paused",
            _ => true
        });
    }
    private JobCommand? _command;
    private bool CommandInFlight => _command is { Error: null };
    private bool _explicitModel, _jobKnown, _generateAfterPrepare;
    private string? _resultCandidateId;
    private bool _listPredatesResult;
    private float _nextCatalog, _nextJob;

    private void SelectGenerationModel(string providerId, string modelId)
    {
        if (_catalog == null || Busy) throw new InvalidOperationException("请等待生成目录就绪。");
        _providerId = providerId;
        _modelId = modelId;
        _explicitModel = true;
        ClearBrief();
    }

    private void SetGenerationCatalog(NativeClient.GenerationCatalog catalog)
    {
        string? provider = catalog.DefaultInvalid ? null : catalog.ProviderId;
        string? model = catalog.DefaultInvalid ? null : catalog.ModelId;
        // The public catalog can arrive while the first player/kit is binding.
        // Apply its default once the view is ready, even if the file stayed the same.
        bool updateDefault = !_explicitModel && _brief == null && _prepareTask == null && _pendingKit == null &&
            (provider != _providerId || model != _modelId);
        if (_catalog?.Signature == catalog.Signature && !updateDefault) return;
        _catalog = catalog;
        _nextCatalog = Time.unscaledTime + 2;
        if (updateDefault)
        {
            _providerId = provider;
            _modelId = model;
        }
        _panel.SetGenerationCatalog(catalog.Providers, _providerId, _modelId, catalog.Notices);
    }

    private void ClearBrief()
    {
        _brief = null;
        if (_command?.Error != null) _command = null;
        DisplayGeneration();
    }

    private bool CanGenerate => _jobKnown && !CommandInFlight && _job?.Running != true && _job?.Status != "paused" &&
        (_job == null || (_brief != null && _job.RequestId != _brief.Id));

    private void GenerateCurrent(string viewId, string style, string mode, bool useOriginal)
    {
        RequireIdle();
        if (!CanGenerate) throw new InvalidOperationException("请先检查当前任务。生成另一张照片需要重新准备描述。");
        if (_brief != null) SubmitBrief();
        else
        {
            PrepareCurrent(viewId, style, mode, useOriginal);
            _generateAfterPrepare = true;
        }
    }

    private void SubmitBrief()
    {
        var context = _context!;
        CurrentPage(context, _viewId!);
        if (_catalog?.Providers.FirstOrDefault(p => p.Id == _providerId)?.Models
                .FirstOrDefault(m => m.Id == _modelId)?.Ready != true)
            throw new InvalidOperationException("当前模型尚未就绪，请检查生成设置。");
        _command = new(_brief!.Id, JobAction.Submit);
        _jobTask = _client.Generate(context, _brief!.Id);
        _panel.SetJobState("正在提交本次描述…", false, false, false);
    }

    private void ControlGeneration(bool resume)
    {
        var job = _job;
        if (_context == null || job == null || !_jobKnown || CommandInFlight || !(resume ? job.CanResume : job.CanStop)) return;
        CurrentPage(_context, _viewId!);
        _command = new(job.RequestId, resume ? JobAction.Resume : JobAction.Stop);
        _jobTask = _client.ControlJob(_context, job, resume);
        _panel.SetJobState(resume ? "正在继续查询…" : "正在停止等待…", false, false, false);
    }

    private void DisplayGeneration()
    {
        string text = _job?.Message ?? "";
        PanelTone tone = PanelTone.Normal;
        if (CommandInFlight) text = "正在处理生成任务…";
        else if (_command?.Error is string error)
        {
            text = "生成任务操作未确认：" + error;
            tone = PanelTone.Error;
        }
        else if (!_jobKnown) text = "正在核对已有任务…";
        else if (_job != null)
        {
            bool needsBrief = !_job.Running && !CanGenerate && _job.Status != "paused";
            if (needsBrief) text += " 如需新照片，请重新准备描述。";
            if (_job.Status is "failed" or "uncertain") tone = PanelTone.Error;
            else if (_job.Status == "paused" || needsBrief) tone = PanelTone.Attention;
        }
        bool controls = _jobKnown && !CommandInFlight;
        _panel.SetJobState(text, CanGenerate, controls && _job?.CanStop == true, controls && _job?.CanResume == true, tone);
    }

    private void PollGeneration()
    {
        if (!_helper.Verified) return;
        float now = Time.unscaledTime;
        if (_catalogTask?.IsCompleted == true)
        {
            var task = _catalogTask; _catalogTask = null;
            try
            {
                SetGenerationCatalog(task.GetAwaiter().GetResult());
                _panel.SetCatalogReadError(null);
            }
            catch (Exception error) { _panel.SetCatalogReadError(error.Message); }
            _nextCatalog = now + 2;
        }
        if (_catalogTask == null && now >= _nextCatalog) _catalogTask = _client.Providers(_catalog);
        if (_context == null || _deletion?.Context.PlayerKey == _context.PlayerKey) return;

        if (_jobTask?.IsCompleted == true)
        {
            var task = _jobTask; _jobTask = null;
            var command = CommandInFlight ? _command : null;
            try
            {
                var job = task.GetAwaiter().GetResult();
                if (command != null || _command?.ConfirmedBy(job) == true) _command = null;
                bool completed = job?.Status == "completed" && job != _job;
                _jobKnown = true;
                _job = job;
                DisplayGeneration();
                if (completed && job!.CandidateId is string candidate)
                {
                    if (_importTask != null) _resultCandidateId = candidate;
                    else if (_portraits?.Candidates.Any(c => c.Id == candidate) == true) SelectCandidate(candidate);
                    else
                    {
                        _resultCandidateId = candidate;
                        _listPredatesResult = _listTask != null;
                        RefreshCandidates();
                    }
                }
            }
            catch (Exception error)
            {
                _jobKnown = false; // Reconcile by GET before offering another submission.
                if (command != null)
                {
                    _command = command with { Error = error.Message };
                    DisplayGeneration();
                }
                else _panel.SetJobState(_command?.Error is string original
                    ? "生成任务操作未确认：" + original + " 正在重查…"
                    : "读取任务状态暂时失败，正在重查…", false, false, false, PanelTone.Error);
            }
            _nextJob = now + 2;
        }
        if (_jobTask == null && (!_jobKnown || _job?.Running == true || _job is { Status: "paused", CanResume: false }) && now >= _nextJob &&
            _detachedCommand is not { IsCompleted: false })
        {
            _detachedCommand = null;
            _jobTask = _client.LatestJob(_context);
        }
    }

    private void CloseGeneration()
    {
        if (CommandInFlight) _detachedCommand = _jobTask;
        _command = null;
        _catalog = null;
        _catalogTask = null;
        _job = null;
        _jobTask = null;
        _resultCandidateId = null;
        _listPredatesResult = false;
        _jobKnown = _generateAfterPrepare = false;
        _nextCatalog = _nextJob = 0;
    }
}
