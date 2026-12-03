using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using UnityEngine.UIElements;

namespace Mymod.FM27;

public sealed partial class Plugin
{
    private readonly CareerCleanupPrompt _cleanupPrompt = new();
    private readonly Queue<NativeClient.CleanupItem> _cleanupItems = new();
    private bool _cleanupChecked;
    private Task<NativeClient.CleanupItem[]>? _cleanupList;
    private Task? _cleanupDecision;
    private string? _cleanupView;

    private void ResetCareerCleanup()
    {
        _cleanupChecked = false;
        _cleanupList = null;
        _cleanupDecision = null;
        _cleanupView = null;
        _cleanupItems.Clear();
    }

    private void CheckCareerCleanup()
    {
        if (_cleanupChecked) return;
        _cleanupChecked = true;
        _cleanupList = _client.CareerCleanupItems();
    }

    // Offer only as a player panel opens. If the list arrives later, use the next opening.
    private void OfferCareerCleanup(VisualElement root)
    {
        if (!_panel.CanOfferCleanup || _cleanupDecision != null || _cleanupPrompt.IsOpen) return;
        if (_cleanupList?.IsCompleted == true)
        {
            var task = _cleanupList;
            _cleanupList = null;
            try { foreach (var item in task.GetAwaiter().GetResult()) _cleanupItems.Enqueue(item); }
            catch (Exception error) { Log.LogWarning("Read career cleanup list: " + error.Message); }
        }
        if (!_cleanupItems.TryPeek(out var next)) return;
        var view = _viewId;
        _cleanupPrompt.Open(root, next.Label, next.Count, next.Bytes, action =>
        {
            if (_viewId != view || !_cleanupPrompt.IsOpen || _cleanupDecision != null) return;
            _cleanupView = view;
            _cleanupDecision = _client.DecideCareerCleanup(next.CareerId, action);
        });
    }

    private void PollCleanupDecision(VisualElement root)
    {
        if (_cleanupDecision?.IsCompleted != true) return;
        var task = _cleanupDecision;
        _cleanupDecision = null;
        bool current = _viewId == _cleanupView && _cleanupPrompt.IsOpen;
        _cleanupView = null;
        try
        {
            task.GetAwaiter().GetResult();
            _cleanupItems.Dequeue();
            if (current)
            {
                _cleanupPrompt.Close();
                OfferCareerCleanup(root);
            }
        }
        catch (Exception error)
        {
            if (current) _cleanupPrompt.SetError(error.Message);
            else Log.LogWarning("Career cleanup decision: " + error.Message);
        }
    }
}
