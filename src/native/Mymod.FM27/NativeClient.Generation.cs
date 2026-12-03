using System;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;

namespace Mymod.FM27;

internal sealed partial class NativeClient
{
    internal sealed record GenerationCatalog(PanelGenerationProvider[] Providers, string? ProviderId, string? ModelId,
        bool DefaultInvalid, string Notices, string Signature);
    internal sealed record Job(string Id, string RequestId, string PlayerKey, string Status, string Message,
        string? CandidateId, bool CanResume, bool CanStop)
    {
        public bool Running => Status is "queued" or "submitting" or "polling" or "downloading";
    }

    internal NativeHelper Helper(string projectRoot, string python) => new(Http, projectRoot, python);

    private static GenerationCatalog ParseCatalog(JsonElement body, string? signature = null)
    {
        var providers = body.GetProperty("providers").EnumerateArray().Where(p => p.GetProperty("enabled").GetBoolean())
            .Select(p => new PanelGenerationProvider(p.GetProperty("id").GetString()!, p.GetProperty("label").GetString()!,
                p.GetProperty("models").EnumerateArray().Where(m => m.GetProperty("enabled").GetBoolean()).Select(m =>
                {
                    var caps = m.GetProperty("capabilities");
                    bool hasRecord = m.TryGetProperty("verified_capabilities", out var record) && record.ValueKind == JsonValueKind.Object;
                    bool verifiedText = hasRecord && record.TryGetProperty("text_to_image", out var text) && text.ValueKind == JsonValueKind.True;
                    var counts = hasRecord && record.TryGetProperty("reference_image_counts", out var refs)
                        ? refs.EnumerateArray().Select(n => n.GetInt32()).ToArray()
                        : Array.Empty<int>();
                    return new PanelGenerationModel(m.GetProperty("id").GetString()!, m.GetProperty("label").GetString()!,
                        m.GetProperty("credential_configured").GetBoolean(), m.GetProperty("adapter_available").GetBoolean(),
                        m.GetProperty("ready").GetBoolean(), caps.GetProperty("text_to_image").GetBoolean(),
                        caps.GetProperty("reference_images").GetBoolean() ? caps.GetProperty("max_reference_images").GetInt32() : 0,
                        verifiedText, counts);
                }).ToArray())).Where(p => p.Models.Length > 0).ToArray();
        return new(providers, body.GetProperty("default_provider").GetString(), body.GetProperty("default_model").GetString(),
            body.GetProperty("default_invalid").GetBoolean(),
            string.Join("\n", body.GetProperty("errors").EnumerateArray().Select(e => e.GetString())), signature ?? body.GetRawText());
    }

    internal async Task<GenerationCatalog> Providers(GenerationCatalog? previous)
    {
        using var response = await Http.GetAsync("api/providers").ConfigureAwait(false);
        using var result = await Read(response).ConfigureAwait(false);
        string signature = result.RootElement.GetRawText();
        return previous?.Signature == signature ? previous : ParseCatalog(result.RootElement, signature);
    }

    internal async Task<Job?> LatestJob(Context context)
    {
        using var response = await Http.GetAsync("api/native/generation?player_key=" + Uri.EscapeDataString(context.PlayerKey) +
            "&view_id=" + Uri.EscapeDataString(context.ViewId)).ConfigureAwait(false);
        using var result = await Read(response).ConfigureAwait(false);
        var job = result.RootElement.GetProperty("job");
        return job.ValueKind == JsonValueKind.Null ? null : ReadJob(job, context);
    }

    internal async Task<Job?> Generate(Context context, string requestId)
    {
        using var result = await Post("api/native/generate", new { view_id = context.ViewId, player_key = context.PlayerKey,
            request_id = requestId }).ConfigureAwait(false);
        var job = ReadJob(result.RootElement.GetProperty("job"), context);
        if (job.RequestId != requestId) throw new InvalidOperationException("生成任务的描述编号不匹配。");
        return job;
    }

    internal async Task<Job?> ControlJob(Context context, Job original, bool resume)
    {
        using var result = await Post("api/native/generation/" + (resume ? "resume" : "stop"),
            new { view_id = context.ViewId, player_key = context.PlayerKey, job_id = original.Id }).ConfigureAwait(false);
        var job = ReadJob(result.RootElement.GetProperty("job"), context);
        if (job.Id != original.Id || job.RequestId != original.RequestId)
            throw new InvalidOperationException("返回的生成任务编号不匹配。");
        return job;
    }

    private static Job ReadJob(JsonElement data, Context context)
    {
        string key = data.GetProperty("player_key").GetString()!;
        if (key != context.PlayerKey) throw new InvalidOperationException("生成任务不属于当前球员。");
        return new(data.GetProperty("id").GetString()!, data.GetProperty("request_id").GetString()!, key,
            data.GetProperty("status").GetString()!, data.GetProperty("message").GetString() ?? "",
            data.TryGetProperty("candidate_id", out var candidate) ? candidate.GetString() : null,
            data.GetProperty("can_resume").GetBoolean(), data.GetProperty("can_stop").GetBoolean());
    }
}
