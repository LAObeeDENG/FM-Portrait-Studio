using System;
using System.Diagnostics;
using System.IO;
using System.Threading.Tasks;
using UnityEngine;

namespace Mymod.FM27;

public sealed partial class Plugin
{
    private OriginalPortrait? _original;
    private Task<NativeClient.Kit>? _kitTask;
    private string? _kitClub;
    private bool _kitChanged, _pickingKit;
    private Task<SelectedImage?>? _pickerTask;
    private Task<(string RequestId, string Directory)>? _exportTask;
    private Task<byte[]>? _kitPreviewTask;
    private SelectedImage? _kitFile;
    private Texture2D? _pendingKitTexture, _savedKitTexture;

    private bool Busy => _pendingProfile != null || _prepareTask != null || _listTask != null || _importTask != null || _deletion != null ||
        _applyTask != null || _refreshing != null || _reportTask != null || _pickerTask != null ||
        _kitPreviewTask != null || _kitTask != null || _exportTask != null;

    private void ReadOriginal(SI.UI.Image? image, string id)
    {
        if (_original != null) UnityEngine.Object.Destroy(_original.Preview);
        _original = null;
        try { _original = OriginalPortrait.Capture(image, id); }
        catch (Exception error) { Log.LogWarning("Cannot capture this original portrait: " + error.Message); }
        _panel.SetOriginalPortrait(_original?.Preview, _original == null
            ? "未取得当前球员的原始3D头像" : $"游戏原始3D头像 · ID {id}");
    }

    private static Texture2D DecodeImage(byte[] bytes)
    {
        var texture = new Texture2D(2, 2, TextureFormat.RGBA32, false);
        try
        {
            if (!ImageConversion.LoadImage(texture, bytes, markNonReadable: true)) throw new InvalidOperationException("图片解码失败。");
            return texture;
        }
        catch { UnityEngine.Object.Destroy(texture); throw; }
    }

    private void ExportMaterials(string viewId)
    {
        RequireIdle();
        var context = _context!;
        var brief = _brief ?? throw new InvalidOperationException("请先准备本次照片描述。");
        CurrentPage(context, viewId);
        _exportTask = _client.Export(context, brief.Id);
        _panel.SetBusy(true);
        _panel.SetStatus("正在导出描述和参考图…");
    }

    private void SelectImageFile(bool kit)
    {
        RequireIdle();
        if (!kit && _brief == null) throw new InvalidOperationException("请先准备本次照片描述。");
        _pickingKit = kit;
        _pickerTask = WindowsImagePicker.Choose(kit ? "选择球队球衣参考图" : "选择本次生成的候选照片");
        _panel.SetBusy(true);
    }

    private void ChangeKit(bool remove)
    {
        RequireIdle();
        if (!remove && _kitFile == null) throw new InvalidOperationException("请先选择并预览球衣图片。");
        CurrentPage(_context!, _viewId!);
        if (string.IsNullOrWhiteSpace(_kitClub)) throw new InvalidOperationException("请重新打开面板确认球队。");
        _kitChanged = true;
        _kitTask = _client.ChangeKit(_context!, _kitClub, remove ? null : _kitFile);
        _panel.SetBusy(true);
    }

    private void PollMaterials()
    {
        if (_exportTask?.IsCompleted == true)
        {
            var task = _exportTask; _exportTask = null;
            try
            {
                var (requestId, folder) = task.GetAwaiter().GetResult();
                if (_brief?.Id == requestId)
                {
                    if (!Path.IsPathFullyQualified(folder) || !Directory.Exists(folder))
                        throw new DirectoryNotFoundException("未找到导出文件夹。");
                    Process.Start(new ProcessStartInfo(folder) { UseShellExecute = true })?.Dispose();
                    _panel.SetStatus("已打开本次导出文件夹。");
                }
            }
            catch (Exception error) { _panel.SetStatus("导出或打开文件夹失败：" + error.Message, PanelTone.Error); }
            finally { _panel.SetBusy(Busy); }
        }
        if (_pickerTask?.IsCompleted == true)
        {
            var task = _pickerTask; _pickerTask = null;
            try
            {
                var file = task.GetAwaiter().GetResult();
                if (file != null && _context != null)
                {
                    CurrentPage(_context, _viewId!);
                    if (_pickingKit)
                    {
                        _kitFile = file;
                        _kitPreviewTask = _client.PreviewKit(_context, file);
                    }
                    else if (_brief != null) _importTask = _client.Import(_context, _brief.Id, file);
                }
            }
            catch (Exception error) { _panel.SetStatus("无法选择图片：" + error.Message, PanelTone.Error); }
            finally { _panel.SetBusy(Busy); }
        }
        if (_kitPreviewTask?.IsCompleted == true)
        {
            var task = _kitPreviewTask; _kitPreviewTask = null;
            try
            {
                _pendingKitTexture = DecodeImage(task.GetAwaiter().GetResult());
                _panel.SetPendingKit(_kitFile!.Name, _pendingKitTexture);
            }
            catch (Exception error) { DiscardPendingKit(); _panel.SetStatus("无法预览球衣：" + error.Message, PanelTone.Error); }
            finally { _panel.SetBusy(Busy); }
        }
        if (_kitTask?.IsCompleted == true)
        {
            var task = _kitTask; _kitTask = null;
            bool changed = _kitChanged; _kitChanged = false;
            Texture2D? thumbnail = null;
            try
            {
                var kit = task.GetAwaiter().GetResult();
                string summary = string.IsNullOrWhiteSpace(kit.Club) ? kit.Summary : kit.Club + " · " + kit.Summary;
                try { if (kit.Thumbnail != null) thumbnail = DecodeImage(kit.Thumbnail); }
                catch (Exception error)
                {
                    summary += "（缩略图暂不可用）";
                    Log.LogWarning("Kit thumbnail: " + error.Message);
                }
                _kitClub = kit.Club;
                _panel.SetKit(summary, thumbnail, !string.IsNullOrWhiteSpace(kit.Club), kit.HasOverride, preservePrepared: !changed);
                if (_savedKitTexture != null) UnityEngine.Object.Destroy(_savedKitTexture);
                _savedKitTexture = thumbnail;
                thumbnail = null;
                DiscardPendingKit();
                if (changed) _panel.SetStatus(kit.HasOverride ? "球队球衣已保存。" : "已移除上传款，恢复游戏球衣。");
            }
            catch (Exception error)
            {
                if (!changed)
                {
                    _kitClub = null;
                    _panel.SetKit("未能确认球队，请重新准备描述。", null, false, false, preservePrepared: true);
                }
                _panel.SetStatus("球队球衣：" + error.Message, PanelTone.Error);
            }
            finally
            {
                if (thumbnail != null) UnityEngine.Object.Destroy(thumbnail);
                _panel.SetBusy(Busy);
            }
        }
    }

    private void DiscardPendingKit()
    {
        if (_pendingKitTexture != null) UnityEngine.Object.Destroy(_pendingKitTexture);
        _pendingKitTexture = null;
        _kitFile = null;
    }

    private void CloseMaterials()
    {
        _pickerTask = null; _kitPreviewTask = null; _kitTask = null; _exportTask = null;
        _kitChanged = false;
        _kitClub = null;
        DiscardPendingKit();
        if (_savedKitTexture != null) UnityEngine.Object.Destroy(_savedKitTexture);
        if (_original != null) UnityEngine.Object.Destroy(_original.Preview);
        _savedKitTexture = null;
        _original = null;
    }
}
