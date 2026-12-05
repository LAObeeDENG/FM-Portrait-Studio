using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using UnityEngine.UIElements;

namespace Mymod.FM27;

public sealed partial class Plugin
{
    private readonly CareerCleanupPrompt _cleanupPrompt = new();
    private readonly Queue<NativeClient.CleanupItem> _cleanupItems = new();
    private Task<NativeClient.CleanupItem[]>? _cleanupList;
    private Task? _cleanupDecision;
    private string? _cleanupView;

    private void ResetCareerCleanup()
    {
        // Drop this view's suggestions, but let an already confirmed action finish.
        _cleanupPrompt.Close();
        _cleanupList = null;
        _cleanupItems.Clear();
    }

    private void CheckCareerCleanup()
    {
        // A previous view's decision must reach the server before we read its receipt.
        if (_cleanupDecision != null) return;
        _cleanupList = _client.CareerCleanupItems();
    }

    // Only inspect the existing task on UI ticks. Never start a request from this loop.
    private void OfferCareerCleanup(VisualElement root)
    {
        if (_cleanupList == null && _cleanupItems.Count == 0) return;
        if (_cleanupList?.IsCompleted == true)
        {
            var task = _cleanupList;
            _cleanupList = null;
            try { foreach (var item in task.GetAwaiter().GetResult()) _cleanupItems.Enqueue(item); }
            catch (Exception error) { Log.LogWarning("Read career cleanup list: " + error.Message); }
        }
        if (!_cleanupItems.TryPeek(out var next) || _cleanupDecision != null || _cleanupPrompt.IsOpen ||
            _context is not { } context || context.ViewId != _viewId || context.SaveContext != _activeSave ||
            context.LoadId != _loadId || Busy || _imageTask != null || !_jobKnown || _job?.Running == true ||
            !_panel.CanOfferCleanup) return;
        _cleanupPrompt.Open(root, next.Label, next.Count, next.Bytes, action =>
        {
            if (_viewId != context.ViewId || !_panel.IsOpen || !_cleanupPrompt.IsOpen || _cleanupDecision != null ||
                !_cleanupItems.TryPeek(out var current) || !ReferenceEquals(next, current)) return;
            CurrentPage(context, context.ViewId);
            _cleanupView = context.ViewId;
            _cleanupDecision = _client.DecideCareerCleanup(next.CareerId, action);
        });
    }

    private void PollCleanupDecision()
    {
        if (_cleanupDecision?.IsCompleted != true) return;
        var task = _cleanupDecision;
        _cleanupDecision = null;
        bool current = _viewId == _cleanupView && _cleanupPrompt.IsOpen;
        _cleanupView = null;
        try
        {
            task.GetAwaiter().GetResult();
            if (current)
            {
                _cleanupItems.Dequeue();
                _cleanupPrompt.Close();
            }
        }
        catch (Exception error)
        {
            if (current) _cleanupPrompt.SetError(error.Message);
            else Log.LogWarning("Career cleanup decision: " + error.Message);
        }
        if (!current && _context != null) CheckCareerCleanup();
    }
}
