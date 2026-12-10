using System;
using System.Collections.Generic;
using System.Linq;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Threading.Tasks;

namespace Mymod.FM27;

// Credentials and remote image traffic stay in the local helper.
internal sealed partial class NativeClient
{
    private static readonly HttpClient Http = new(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false })
    { BaseAddress = new Uri("http://127.0.0.1:8765/"), Timeout = TimeSpan.FromSeconds(20) };
    private readonly string _sessionId = Guid.NewGuid().ToString("N");

    internal sealed record Context(string ViewId, string PlayerKey, string Name, string PlayerId, string SaveContext, string LoadId,
        GenerationCatalog Catalog, string? PortraitTarget);
    internal sealed record Portraits(PanelCandidate[] Candidates, bool HasReference, bool CanRestoreOriginal, bool OriginalActive);
    internal sealed record Brief(string Id, string Text, string KitSummary, string PortrayalSummary, string? PortraitTarget);
    internal sealed record Kit(string Summary, string? Club, bool HasOverride, byte[]? Thumbnail);
    internal sealed record Imported(Portraits Portraits, int Count, string[] Errors);
    internal sealed record Applied(Context Context, string? CandidateId, string TargetId, string OperationId, string? GraphicsDir);
    internal sealed record CleanupItem(string CareerId, string Label, int Count, long Bytes);
    internal sealed record Career(string Status, string? SaveContext, string? CareerId, string? SnapshotId, string Message, bool RestartRequired,
        string? GraphicsDir, GamePortraits.Target[] Targets);

    private static string? GraphicsDir(JsonElement body) =>
        body.TryGetProperty("graphics_dir", out var dir) && dir.ValueKind == JsonValueKind.String ? dir.GetString() : null;

    internal Task<Career> BeginCareer(string loadId) =>
        CareerPost("begin", new { session_id = _sessionId, load_id = loadId, game_version = "FM27" });

    internal async Task<bool> VerifyReload(string loadId, string path, string name)
    {
        try
        {
            using var result = await Post("api/native/career/verify-reload",
                new { session_id = _sessionId, load_id = loadId, save_path = path, load_name = name }).ConfigureAwait(false);
            return result.RootElement.GetProperty("matches").GetBoolean();
        }
        catch (Exception error) when (error is HttpRequestException or OperationCanceledException or InvalidOperationException)
        {
            Plugin.Instance?.Log.LogWarning("Reload comparison unavailable: " + error.Message);
            return false;
        }
    }

    internal Task<Career> ResolveCareer(string loadId, string path, string name) =>
        CareerPost("resolve", new { session_id = _sessionId, load_id = loadId, save_path = path, load_name = name });

    internal Task<Career> CareerStatus(string loadId) =>
        CareerPost("status", new { session_id = _sessionId, load_id = loadId });

    internal Task<Career> CareerRefreshed(string loadId, bool succeeded, string message) =>
        CareerPost("refresh-result", new { session_id = _sessionId, load_id = loadId, succeeded, message });

    private static async Task<Career> CareerPost(string action, object payload)
    {
        using var result = await Post("api/native/career/" + action, payload).ConfigureAwait(false);
        var body = result.RootElement;
        return new Career(body.GetProperty("status").GetString()!,
            body.TryGetProperty("save_context", out var context) ? context.GetString() : null,
            body.TryGetProperty("career_id", out var career) ? career.GetString() : null,
            body.TryGetProperty("snapshot_id", out var snapshot) ? snapshot.GetString() : null,
            body.GetProperty("message").GetString() ?? "",
            body.TryGetProperty("restart_required", out var restart) && restart.GetBoolean(),
            GraphicsDir(body),
            body.TryGetProperty("refresh_targets", out var targets) ? targets.EnumerateArray()
                .Select(t => new GamePortraits.Target(t.GetProperty("player_id").GetString()!, t.GetProperty("active").GetBoolean())).ToArray()
                : Array.Empty<GamePortraits.Target>());
    }

    internal async Task<string> SavedCareer(string load, string career, string parent, string path, string save,
        bool scanRotations, long length, long written)
    {
        var request = new Dictionary<string, object> {
            ["session_id"] = _sessionId, ["load_id"] = load, ["career_id"] = career, ["parent_snapshot_id"] = parent,
            ["save_path"] = path, ["save_id"] = save, ["scan_rotations"] = scanRotations
        };
        if (scanRotations)
        {
            request["output_length"] = length;
            request["output_written_ticks"] = written;
        }
        using var result = await Post("api/native/career/saved", request).ConfigureAwait(false);
        var body = result.RootElement;
        if (body.GetProperty("status").GetString() != "saved" || body.GetProperty("career_id").GetString() != career ||
            body.GetProperty("save_id").GetString() != save) throw new InvalidOperationException("后台返回了另一条保存记录。");
        return body.GetProperty("snapshot_id").GetString() ?? throw new InvalidOperationException("保存结果缺少快照编号。");
    }

    internal async Task<Context> Connect(string viewId, string name, string id, string loadId, string save, Dictionary<string,object?> profile)
    {
        using var result = await Post("api/native/context", new { session_id = _sessionId, load_id = loadId, view_id = viewId, game_version = "FM27",
            name, player_id = id, save_context = save, profile }).ConfigureAwait(false);
        var body = result.RootElement;
        if (body.GetProperty("view_id").GetString() != viewId) throw new InvalidOperationException("面板编号不匹配。");
        string selected = body.GetProperty("save_context").GetString()!;
        if (selected != save) throw new InvalidOperationException("后台识别的生涯已变化。");
        return new Context(viewId, body.GetProperty("player_key").GetString()!, name, id, selected, loadId,
            ParseCatalog(body.GetProperty("generation_catalog")), body.GetProperty("portrait_target_id").GetString());
    }

    internal async Task Release(string? viewId, Task? connecting = null)
    {
        if (connecting != null)
        {
            // A late context POST must not re-register a view after it was released.
            try { await connecting.ConfigureAwait(false); }
            catch { /* The server may have bound this view before the response failed. */ }
        }
        try
        {
            var body = new Dictionary<string, string> { ["session_id"] = _sessionId };
            if (viewId != null) body["view_id"] = viewId;
            using var result = await Post("api/native/release", body).ConfigureAwait(false);
        }
        catch (Exception error) { Plugin.Instance?.Log.LogWarning("Release portrait session/view: " + error.Message); }
    }

    internal async Task<Portraits> List(Context context)
    {
        var path = "api/native/portraits?player_key=" + Uri.EscapeDataString(context.PlayerKey) + "&view_id=" + Uri.EscapeDataString(context.ViewId);
        // A closed local connection can race a profile switch. Retry only this read.
        HttpResponseMessage reply;
        try { reply = await Http.GetAsync(path); }
        catch (HttpRequestException error) when (error.InnerException is System.IO.IOException)
        {
            reply = await Http.GetAsync(path);
        }
        using var response = reply;
        using var result = await Read(response);
        return ParsePortraits(result.RootElement, context);
    }

    internal async Task<Portraits> DeleteCandidate(Context context, string candidateId)
    {
        using var result = await Post("api/native/delete-candidate", new { view_id = context.ViewId, player_key = context.PlayerKey,
            candidate_id = candidateId });
        return ParsePortraits(result.RootElement, context);
    }

    internal async Task<CleanupItem[]> CareerCleanupItems()
    {
        using var response = await Http.GetAsync("api/native/career-cleanup").ConfigureAwait(false);
        using var result = await Read(response).ConfigureAwait(false);
        return result.RootElement.GetProperty("items").EnumerateArray().Select(item => new CleanupItem(
            item.GetProperty("career_id").GetString()!, item.GetProperty("label").GetString()!,
            item.GetProperty("candidate_count").GetInt32(), item.GetProperty("bytes").GetInt64())).ToArray();
    }

    internal async Task DecideCareerCleanup(string careerId, string action)
    {
        using var result = await Post("api/native/career-cleanup", new { career_id = careerId, action }).ConfigureAwait(false);
        if (result.RootElement.GetProperty("status").GetString() != (action == "delete" ? "deleted" : "kept"))
            throw new InvalidOperationException("未确认本次生涯清理决定。");
    }

    internal async Task<Brief> Prepare(Context context, Dictionary<string, object?> profile, string style, string identityMode, string? resourceId, byte[]? original,
        string providerId, string modelId)
    {
        if (original != null)
        {
            using var uploaded = await Post("api/native/original-portrait", new { view_id = context.ViewId, player_key = context.PlayerKey,
                resource_id = resourceId, image_base64 = Convert.ToBase64String(original) });
            Check(uploaded.RootElement, context);
            if (!uploaded.RootElement.GetProperty("available").GetBoolean())
                throw new InvalidOperationException("本次要求的原始3D头像未保存。");
        }
        using var result = await Post("api/native/prepare", new { view_id = context.ViewId, player_key = context.PlayerKey, style,
            name = context.Name, player_id = context.PlayerId, save_context = context.SaveContext, profile,
            identity_mode = identityMode, use_original_portrait = original != null, provider_id = providerId, model_id = modelId });
        var body = result.RootElement;
        Check(body, context);
        var roles = body.GetProperty("references").EnumerateArray()
            .Select(r => r.GetProperty("purpose").GetString()!).ToArray();
        string kitSummary = "本次球衣：素色（未取得球衣资料）";
        if (body.TryGetProperty("kit_selection", out var kit) && kit.ValueKind == JsonValueKind.Object)
        {
            bool uploadedKit = kit.TryGetProperty("image_url", out var url) && url.ValueKind == JsonValueKind.String;
            bool keeper = kit.TryGetProperty("role", out var role) && role.GetString() == "keeper";
            string source = roles.Contains("kit") ? "附球衣图" : uploadedKit ? "球衣图未附，按描述处理" : "游戏内配色";
            kitSummary = $"本次球衣：{(keeper ? "门将款" : "外场款")} · {source}";
        }
        if (roles.Contains("identity")) kitSummary += " · 附已认可人像";
        else if (roles.Contains("game_portrait")) kitSummary += " · 附原始 3D 人像";
        var portrayal = body.GetProperty("portrayal");
        string portrayalSummary = portrayal.GetProperty("selected").GetString() switch
        {
            "studio_fixed" => "人物表现：标准正面定妆，平视镜头。",
            "neutral" when portrayal.GetProperty("evidence").GetArrayLength() == 0 =>
                "人物表现：尚未读到相关属性，使用基础姿态。",
            "neutral" when portrayal.GetProperty("slots").EnumerateObject().Any(s =>
                s.Value.GetProperty("reason").GetString() is "incomplete" or "insufficient_comparison") =>
                "人物表现：属性资料不足以确认特点，使用自然姿态。",
            "neutral" => "人物表现：属性特点未拉开差异，使用自然姿态。",
            _ => "人物表现：已结合球员属性生成。"
        };
        var snapshot = body.GetProperty("player_snapshot");
        return new Brief(body.GetProperty("id").GetString()!, body.GetProperty("text").GetString()!, kitSummary, portrayalSummary,
            snapshot.TryGetProperty("portrait_target_id", out var target) ? target.GetString() : null);
    }

    internal async Task<(string RequestId, string Directory)> Export(Context context, string requestId)
    {
        using var result = await Post("api/native/export", new { view_id = context.ViewId, player_key = context.PlayerKey,
            request_id = requestId }).ConfigureAwait(false);
        var body = result.RootElement;
        if (body.GetProperty("request_id").GetString() != requestId)
            throw new InvalidOperationException("导出结果与本次描述不匹配。");
        return (requestId, body.GetProperty("export_directory").GetString()!);
    }

    internal async Task<Imported> Import(Context context, string requestId, SelectedImage file)
    {
        using var result = await Post("api/native/import-file", new { view_id = context.ViewId, player_key = context.PlayerKey, request_id = requestId,
            filename = file.Name, image_base64 = Convert.ToBase64String(file.Bytes) });
        var body = result.RootElement;
        return new Imported(ParsePortraits(body, context), body.GetProperty("imported_count").GetInt32(),
                            body.GetProperty("errors").EnumerateArray().Select(e => e.GetString()!).ToArray());
    }

    internal async Task<Kit> Assets(Context context)
    {
        using var response = await Http.GetAsync("api/native/assets?player_key=" + Uri.EscapeDataString(context.PlayerKey) +
            "&view_id=" + Uri.EscapeDataString(context.ViewId));
        using var result = await Read(response);
        return await ParseKit(result.RootElement, context);
    }

    internal async Task<byte[]> PreviewKit(Context context, SelectedImage file)
    {
        using var result = await Post("api/native/preview-kit", new { view_id = context.ViewId, player_key = context.PlayerKey,
            images = new[] { file.Payload() } });
        Check(result.RootElement, context);
        return Convert.FromBase64String(result.RootElement.GetProperty("image_base64").GetString()!);
    }

    internal async Task<Kit> ChangeKit(Context context, string expectedClub, SelectedImage? file)
    {
        using var result = await Post("api/native/team-kit", new { view_id = context.ViewId, player_key = context.PlayerKey,
            expected_club = expectedClub,
            action = file == null ? "remove" : "upload", images = file == null ? Array.Empty<object>() : new[] { file.Payload() } });
        return await ParseKit(result.RootElement, context);
    }

    private static async Task<Kit> ParseKit(JsonElement body, Context context)
    {
        Check(body, context);
        bool hasOverride = body.GetProperty("kit_source_mode").GetString() == "reference";
        string? club = body.GetProperty("club").GetString();
        var kit = body.GetProperty("kit_selection");
        if (kit.ValueKind != JsonValueKind.Object) return new Kit("暂无球队球衣，使用素色。", club, hasOverride, null);
        bool keeper = kit.TryGetProperty("role", out var role) && role.GetString() == "keeper";
        string summary = hasOverride ? "上传参考图 · " + kit.GetProperty("label").GetString()
            : keeper ? "游戏内主场门将球衣" : "游戏内主场外场球衣";
        var url = kit.TryGetProperty("image_url", out var imageUrl) ? imageUrl.GetString() : null;
        byte[]? bytes = null;
        if (!string.IsNullOrWhiteSpace(url))
        {
            var uri = new Uri(Http.BaseAddress!, url);
            if (uri.GetLeftPart(UriPartial.Authority) != Http.BaseAddress!.GetLeftPart(UriPartial.Authority))
                throw new InvalidOperationException("球衣图片应来自当前本地后台。");
            try
            {
                using var response = await Http.GetAsync(uri);
                if (response.IsSuccessStatusCode) bytes = await response.Content.ReadAsByteArrayAsync();
            }
            catch (Exception error) when (error is HttpRequestException or TaskCanceledException)
            { summary += "（缩略图暂不可用）"; }
        }
        return new Kit(summary, club, hasOverride, bytes);
    }

    internal async Task<byte[]> Image(string id)
    {
        if (!Regex.IsMatch(id, "^[a-f0-9]{32}$")) throw new InvalidOperationException("候选图片编号无效。");
        return await Http.GetByteArrayAsync("images/" + id + ".png");
    }

    internal async Task<Applied> ChangePortrait(Context context, string? candidateId)
    {
        var payload = new Dictionary<string, string>
        {
            ["view_id"] = context.ViewId, ["player_key"] = context.PlayerKey, ["name"] = context.Name,
            ["player_id"] = context.PlayerId, ["save_context"] = context.SaveContext
        };
        if (candidateId != null) payload["candidate_id"] = candidateId;
        using var result = await Post(candidateId == null ? "api/native/restore" : "api/native/apply", payload);
        var body = result.RootElement;
        Check(body, context);
        if (body.GetProperty("candidate_id").GetString() != candidateId ||
            body.GetProperty("mode").GetString() != (candidateId == null ? "original" : "candidate"))
            throw new InvalidOperationException("头像操作回执与本次选择不匹配。");
        return new Applied(context, candidateId, body.GetProperty("portrait_target_id").GetString()!,
            body.GetProperty("operation_id").GetString()!, GraphicsDir(body));
    }

    internal async Task RecordRefresh(Applied applied, bool succeeded, string message)
    {
        using var result = await Post("api/native/refresh-result", new { view_id = applied.Context.ViewId, player_key = applied.Context.PlayerKey,
            candidate_id = applied.CandidateId, operation_id = applied.OperationId, succeeded, message });
        Check(result.RootElement, applied.Context);
    }

    private static Portraits ParsePortraits(JsonElement body, Context context)
    {
        Check(body, context);
        string? applied = body.GetProperty("applied_candidate_id").GetString();
        string? accepted = body.GetProperty("accepted_id").GetString();
        var candidates = body.GetProperty("candidates").EnumerateArray().Select(c =>
        {
            string id = c.GetProperty("id").GetString()!;
            return new PanelCandidate(id, c.GetProperty("style").GetString()!, id == applied, id == accepted);
        }).ToArray();
        return new Portraits(candidates, body.GetProperty("reference_url").ValueKind == JsonValueKind.String,
            body.GetProperty("can_restore_original").GetBoolean(), body.GetProperty("original_active").GetBoolean());
    }

    private static void Check(JsonElement body, Context context)
    {
        if (body.GetProperty("view_id").GetString() != context.ViewId || body.GetProperty("player_key").GetString() != context.PlayerKey)
            throw new InvalidOperationException("返回结果不属于当前人物或面板。");
    }

    private static async Task<JsonDocument> Post(string route, object payload)
    {
        using var content = new StringContent(JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json");
        using var response = await Http.PostAsync(route, content).ConfigureAwait(false);
        return await Read(response).ConfigureAwait(false);
    }

    private static async Task<JsonDocument> Read(HttpResponseMessage response)
    {
        using var stream = await response.Content.ReadAsStreamAsync().ConfigureAwait(false);
        var data = await JsonDocument.ParseAsync(stream).ConfigureAwait(false);
        if (response.IsSuccessStatusCode) return data;
        string error = data.RootElement.TryGetProperty("error", out var detail) ? detail.GetString()! : response.ReasonPhrase!;
        data.Dispose();
        throw new InvalidOperationException(error);
    }
}
