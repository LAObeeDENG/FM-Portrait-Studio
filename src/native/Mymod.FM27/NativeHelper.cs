using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Net.Sockets;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

namespace Mymod.FM27;

// FM never contacts an image provider directly. An existing development service
// can be reused, but only the helper started with our PID follows FM on exit.
internal sealed class NativeHelper
{
    private readonly HttpClient _http;
    private readonly string _projectRoot, _python;
    private readonly CancellationTokenSource _ending = new();
    private Process? _started;
    private Task? _attempt;
    private readonly object _gate = new();
    internal bool Development { get; private set; }
    internal bool Verified { get; private set; }

    internal NativeHelper(HttpClient http, string projectRoot, string python)
    {
        _http = http;
        _projectRoot = projectRoot;
        _python = python;
    }

    internal static string ProjectRoot(string configured, string evidence)
    {
        if (!string.IsNullOrWhiteSpace(configured)) return configured;
        if (Path.IsPathFullyQualified(evidence) && evidence.EndsWith(
            Path.Combine("local", "fm_native", "events.jsonl"), StringComparison.OrdinalIgnoreCase))
            return new FileInfo(evidence).Directory!.Parent!.Parent!.FullName;
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), "Sports Interactive", "mymod");
    }

    internal void OpenConfiguration()
    {
        string path = Path.Combine(_projectRoot, "local", "providers.json");
        if (!File.Exists(path)) throw new FileNotFoundException("请先连接本地组件以初始化 providers.json。");
        var editor = new ProcessStartInfo("notepad.exe") { UseShellExecute = false };
        editor.ArgumentList.Add(path);
        Process.Start(editor)?.Dispose();
    }

    internal Task EnsureReady()
    {
        lock (_gate)
        {
            if (_attempt is not { IsCompleted: false }) _attempt = Connect(_ending.Token);
            return _attempt;
        }
    }

    private async Task Connect(CancellationToken ending)
    {
        ending.ThrowIfCancellationRequested();
        Verified = false;
        if (await Probe(ending).ConfigureAwait(false)) return;
        if (!Path.IsPathFullyQualified(_projectRoot) || !File.Exists(Path.Combine(_projectRoot, "run.py")))
            throw new InvalidOperationException("找不到项目的 run.py，请检查插件 Helper / ProjectRoot 路径。");
        lock (_gate)
        {
            ending.ThrowIfCancellationRequested();
            if (_started == null || _started.HasExited)
            {
                _started?.Dispose();
                var start = new ProcessStartInfo(Interpreter()) { UseShellExecute = false, CreateNoWindow = true,
                    WindowStyle = ProcessWindowStyle.Hidden, WorkingDirectory = _projectRoot };
                foreach (string arg in new[] { "-B", "-X", "utf8", "run.py", "--native", "--owner-pid", Environment.ProcessId.ToString() })
                    start.ArgumentList.Add(arg);
                _started = Process.Start(start) ?? throw new InvalidOperationException("无法启动本地 Python 组件。");
            }
        }
        var startup = Stopwatch.StartNew();
        while (startup.Elapsed < TimeSpan.FromSeconds(10))
        {
            await Task.Delay(400, ending).ConfigureAwait(false);
            if (await Probe(ending).ConfigureAwait(false)) return;
            lock (_gate)
            {
                if (_started is { HasExited: true } process)
                    throw new InvalidOperationException($"Python 组件退出（{process.ExitCode}）。请检查 Python 依赖及 local/runtime/helper.log。");
            }
        }
        throw new InvalidOperationException("Python 组件尚未就绪，请检查 8765 端口并重试连接。");
    }

    private string Interpreter()
    {
        if (!string.IsNullOrWhiteSpace(_python))
        {
            if (Path.IsPathFullyQualified(_python) && File.Exists(_python)) return _python;
            throw new FileNotFoundException("找不到 Helper / PythonExecutable 指定的解释器，请填写 Python 的完整路径。");
        }
        var directories = new[] { Path.Combine(_projectRoot, ".venv", "Scripts") }
            .Concat((Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator));
        foreach (string entry in directories)
        {
            string dir = entry.Trim().Trim('"');
            if (!Path.IsPathFullyQualified(dir) || dir.EndsWith("\\WindowsApps", StringComparison.OrdinalIgnoreCase)) continue;
            foreach (string exe in new[] { "pythonw.exe", "python.exe" })
                if (File.Exists(Path.Combine(dir, exe))) return Path.Combine(dir, exe);
        }
        throw new FileNotFoundException("未找到 Python。请安装项目运行依赖，或设置 Helper / PythonExecutable。");
    }

    private async Task<bool> Probe(CancellationToken ending)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ending);
        // A closed Windows loopback port can take just over two seconds to report
        // ConnectionRefused. Distinguish that case from an occupied, unresponsive port.
        timeout.CancelAfter(TimeSpan.FromSeconds(5));
        try
        {
            using var response = await _http.GetAsync("api/health", timeout.Token).ConfigureAwait(false);
            if (!response.IsSuccessStatusCode) throw WrongService();
            using var stream = await response.Content.ReadAsStreamAsync(timeout.Token).ConfigureAwait(false);
            using var json = await JsonDocument.ParseAsync(stream, cancellationToken: timeout.Token).ConfigureAwait(false);
            var data = json.RootElement;
            if (data.ValueKind != JsonValueKind.Object ||
                !data.TryGetProperty("service", out var service) || !service.ValueEquals("mymod") ||
                !data.TryGetProperty("project_root", out var root) || root.ValueKind != JsonValueKind.String ||
                !string.Equals(Path.TrimEndingDirectorySeparator(Path.GetFullPath(_projectRoot)),
                    Path.TrimEndingDirectorySeparator(Path.GetFullPath(root.GetString()!)), StringComparison.OrdinalIgnoreCase) ||
                !data.TryGetProperty("pid", out var pid) || !pid.TryGetInt32(out int processId) || processId <= 0 ||
                !data.TryGetProperty("mode", out var mode)) throw WrongService();
            Development = mode.ValueEquals("development");
            if (!Development && (!mode.ValueEquals("native") || !data.TryGetProperty("owner_pid", out var owner) ||
                !owner.TryGetInt32(out int ownerId) || ownerId != Environment.ProcessId)) throw WrongService();
            Verified = true;
            return true;
        }
        catch (HttpRequestException error) when (error.InnerException is SocketException { SocketErrorCode: SocketError.ConnectionRefused })
        { return false; }
        catch (JsonException) { throw WrongService(); }
        catch (OperationCanceledException) when (!ending.IsCancellationRequested)
        { throw new InvalidOperationException("本地组件健康检查超时，请检查 8765 端口后重试。"); }
    }

    private static InvalidOperationException WrongService() =>
        new("8765 端口已由其他服务或其他游戏实例占用，请关闭冲突服务后重试。");

    internal void End()
    {
        lock (_gate)
        {
            _ending.Cancel();
            _started?.Dispose(); // The helper watches owner_pid and saves its task state when FM exits.
            _started = null;
        }
    }
}
