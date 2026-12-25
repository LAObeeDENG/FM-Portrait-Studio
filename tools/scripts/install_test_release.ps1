param(
    [Parameter(Mandatory=$true)][string]$GameDir,
    [switch]$Install
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding($false)
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) { throw '本测试包只支持 Windows。' }
if (![Environment]::Is64BitOperatingSystem) { throw '需要 64 位 Windows。' }
$gameRoot = (Resolve-Path -LiteralPath $GameDir).Path
$documents = [Environment]::GetFolderPath('MyDocuments')
$siRoot = Join-Path $documents 'Sports Interactive'
$runtime = Join-Path $siRoot 'FM27 Portrait Test'
$fmUser = Join-Path $siRoot 'Football Manager 27'
$graphics = Join-Path $fmUser 'graphics'
$dllPath = Join-Path $gameRoot 'BepInEx\plugins\Mymod.FM27\Mymod.FM27.dll'
$cfgPath = Join-Path $gameRoot 'BepInEx\config\local.mymod.fm27.cfg'
$python = Join-Path $runtime 'python\python.exe'
$pythonw = Join-Path $runtime 'python\pythonw.exe'
$settings = Join-Path $runtime 'local\native-settings.json'
$marker = Join-Path $siRoot '.fm27-portrait-test-installing'
$updateMarker = Join-Path $siRoot '.fm27-portrait-update.json'
$ownerPath = Join-Path $gameRoot 'BepInEx\config\local.mymod.fm27.host-owner'
$parkedProxy = Join-Path $gameRoot 'FM27-Portraits-Recovery\影像室加载器\winhttp.dll.disabled'

function Stream-Sha256([IO.Stream]$Reader) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($Reader)).Replace('-', '') }
    finally { $sha.Dispose() }
}

function File-Sha256([string]$Path) {
    $reader = [IO.File]::OpenRead($Path)
    try { return Stream-Sha256 $reader } finally { $reader.Dispose() }
}

function Open-PackStream([string]$Relative) {
    if ($packed.ContainsKey($Relative)) { return $packed[$Relative].Open() }
    return [IO.File]::OpenRead((Join-Path $PSScriptRoot $Relative))
}

function Publish-Stream([string]$Path, [IO.Stream]$Source, [string]$Expected) {
    $directory = [IO.Path]::GetDirectoryName($Path)
    [IO.Directory]::CreateDirectory($directory) | Out-Null
    $temp = Join-Path $directory ([IO.Path]::GetRandomFileName())
    $stream = [IO.File]::Open($temp, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
    try {
        try { $Source.CopyTo($stream); $stream.Flush($true) }
        finally { $stream.Dispose() }
        if ($Expected -and (File-Sha256 $temp) -ne $Expected) { throw '待安装文件校验失败，请重新解压。' }
        [IO.File]::Move($temp, $Path)
    } finally { if ([IO.File]::Exists($temp)) { [IO.File]::Delete($temp) } }
}

function Publish-NewFile([string]$Path, [byte[]]$Bytes) {
    $reader = [IO.MemoryStream]::new($Bytes, $false)
    try { Publish-Stream $Path $reader } finally { $reader.Dispose() }
}

function Publish-PackFile([string]$Relative, [string]$Path) {
    $reader = Open-PackStream $Relative
    try {
        # ZIPs remain open with read sharing only. Recheck the loose plugin at publication.
        $expected = if ($Relative -eq 'plugin/Mymod.FM27.dll') { $hashByPath[$Relative] }
        Publish-Stream $Path $reader $expected
    } finally { $reader.Dispose() }
}

function Assert-PackRelative([string]$Relative) {
    foreach ($part in $Relative.Split('/')) {
        if (!$part -or $part.IndexOfAny([IO.Path]::GetInvalidFileNameChars()) -ge 0 -or
            $part.EndsWith('.') -or $part.EndsWith(' ') -or $part -match '^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)') {
            throw '文件清单路径无效。'
        }
    }
}

function Get-HostVersion([string[]]$Names) {
    # Each family ships together. Read metadata only, without loading game code.
    $first = $null
    foreach ($name in $Names) {
        $path = Join-Path $gameRoot "BepInEx\core\$name.dll"
        if (!(Test-UpdatePath $path $false)) { throw "已有加载器缺少 $name.dll。请用原补丁修复，已保留现有文件。" }
        try { $assembly = [Reflection.AssemblyName]::GetAssemblyName($path) }
        catch { throw "无法识别 $name.dll。请检查原补丁是否完整。" }
        if ($assembly.Name -ne $name) { throw "已有加载器的 $name.dll 与文件名不符，请检查原补丁。" }
        $product = [Diagnostics.FileVersionInfo]::GetVersionInfo($path).ProductVersion
        if (!$first) {
            $first = @{ Version=$assembly.Version; Product=$product }
        } elseif ($assembly.Version -ne $first.Version -or $product -ne $first.Product) {
            throw "加载器组件混装，$name 与 $($Names[0]) 版本不同。请用原补丁修复，已保留现有文件。"
        }
    }
    return $first
}

function Test-OtherPlugins {
    foreach ($name in 'plugins','patchers') {
        $folder = Join-Path $gameRoot "BepInEx\$name"
        if (!(Test-UpdatePath $folder $true)) { continue }
        foreach ($file in Get-ChildItem -LiteralPath $folder -Recurse -Force) {
            if (($file.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
                (!$file.PSIsContainer -and $file.FullName -ne $dllPath)) { return $true }
        }
    }
    return $false
}

function Test-StockHost {
    foreach ($file in 'doorstop_config.ini','BepInEx/core/BepInEx.Core.dll','BepInEx/core/BepInEx.Unity.IL2CPP.dll') {
        $path = Join-Path $gameRoot $file
        if (!(Test-UpdatePath $path $false) -or (File-Sha256 $path) -ne $hashByPath["host/$file"]) { return $false }
    }
    return $true
}

# be.760 reuses a ZIP by name, even if a previous download was interrupted.
# Fetch before the first installation writes anything, and never execute downloaded code here.
function Get-UnityCache([bool]$NewHost) {
    # Multiple proxies belong to the existing setup. Never repair its cache or stamp.
    if ($doorstopEntry.Multiple) { return }
    $stale = $null
    if (!$NewHost) {
        $core = Join-Path $gameRoot 'BepInEx\interop\UnityEngine.CoreModule.dll'
        if ((Test-UpdatePath $core $false) -or !(Test-StockHost) -or (Test-OtherPlugins)) { return }
        if (!$restoreProxy -and ($doorstopEntry.Name -ne 'winhttp.dll' -or
            (File-Sha256 (Join-Path $gameRoot 'winhttp.dll')) -ne $hashByPath['host/winhttp.dll'])) { return }
    }
    $unity = Join-Path $gameRoot 'UnityPlayer.dll'
    if (!(Test-UpdatePath $unity $false)) { throw '游戏缺少 UnityPlayer.dll，请在游戏平台验证游戏文件。' }
    $version = [Diagnostics.FileVersionInfo]::GetVersionInfo($unity).FileVersion
    if ($version -notmatch '^6000\.3\.18(?:\.|$)') {
        if ($NewHost) { throw '当前 Unity 版本尚未验证，未启用加载器。请核对 FM 版本。' }
        return
    }
    $cache = Join-Path $gameRoot 'BepInEx\unity-libs\6000.3.18.zip'
    $expected = 'E84BEDD41486A682CF3482E7DD029ECA950F733B0F193C7D4581EAB875ADCC9E'
    if (!$NewHost) {
        $cfg = Join-Path $gameRoot 'BepInEx\config\BepInEx.cfg'
        if (Test-UpdatePath $cfg $false) {
            $options = Get-UpdateIni $cfg 'IL2CPP'
            if (($options.ContainsKey('UnityBaseLibrariesSource') -and $options.UnityBaseLibrariesSource -ne 'https://unity.bepinex.dev/libraries/{VERSION}.zip') -or
                ($options.IL2CPPInteropAssembliesPath -and $options.IL2CPPInteropAssembliesPath -ne '{BepInEx}') -or
                $options.UpdateInteropAssemblies -eq 'false') { return }
        }
        # An otherwise matching hash can suppress regeneration even when CoreModule is gone.
        $stampPath = Join-Path $gameRoot 'BepInEx\interop\assembly-hash.txt'
        if (Test-UpdatePath $stampPath $false) { $stale = $stampPath }
    }
    $before = if (Test-UpdatePath $cache $false) { File-Sha256 $cache }
    if ($before -eq $expected) {
        if ($stale) { return @{ Stale=$stale } }
        return
    }
    Write-Host '正在从 BepInEx 下载并核对 Unity 基础库（约 3 MB）…'
    Add-Type -AssemblyName System.Net.Http
    $client = New-Object Net.Http.HttpClient
    $client.Timeout = [TimeSpan]::FromSeconds(35)
    $client.MaxResponseContentBufferSize = 8MB
    $url = 'https://unity.bepinex.dev/libraries/6000.3.18.zip'
    try {
        $bytes = $client.GetByteArrayAsync($url).GetAwaiter().GetResult()
        $reader = [IO.MemoryStream]::new($bytes, $false)
        try { $digest = Stream-Sha256 $reader } finally { $reader.Dispose() }
        if ($digest -ne $expected) { throw '下载内容未通过校验' }
    } catch {
        throw 'Unity 基础库下载或校验失败。请检查网络后重试安装。若原来已无法启动，请用包内的安全停用工具。'
    } finally { $client.Dispose() }
    return @{ Path=$cache; Bytes=$bytes; Before=$before; Stale=$stale }
}

function Save-UnityCache($Cache) {
    if (!$Cache) { return }
    Assert-UpdateClosed
    $path = $Cache.Path
    if ($path -and !$Cache.Before) {
        $null = Test-UpdatePath $path $false
        Publish-NewFile $path $Cache.Bytes
    } elseif ($path) {
        if (!(Test-UpdatePath $path $false) -or (File-Sha256 $path) -ne $Cache.Before) { throw '基础库已变化，请重新检查。' }
        $temp = $path + '.' + [Guid]::NewGuid().ToString('N')
        Publish-NewFile $temp $Cache.Bytes
        try { [IO.File]::Replace($temp, $path, ($temp + '.bak')) }
        finally { if ([IO.File]::Exists($temp)) { [IO.File]::Delete($temp) } }
        Write-Host '已备份并修复旧的 Unity 基础库缓存。'
    }
    if ($Cache.Stale -and (Test-UpdatePath $Cache.Stale $false) -and
        !(Test-UpdatePath (Join-Path $gameRoot 'BepInEx\interop\UnityEngine.CoreModule.dll') $false)) {
        [IO.File]::Move($Cache.Stale, ($Cache.Stale + '.' + [Guid]::NewGuid().ToString('N') + '.bak'))
        Write-Host '已备份失效的接口记录，下次启动 FM 时将重新生成接口。'
    }
}

function Find-Doorstop {
    # Official x64 Doorstop 4.5 (be.760) and 4.6 (be.793/794). Only 4.6 exports DXGI.
    $v46 = '0F39399EBA05DEA9419781187AE2A6B0555AFCDF1859F1319B6213BE7729013B'
    $known = @()
    $other = @()
    foreach ($name in 'winhttp.dll','version.dll','dxgi.dll') {
        $path = Join-Path $gameRoot $name
        if (!(Test-UpdatePath $path $false)) { continue }
        $hash = File-Sha256 $path
        if ($hash -eq $v46 -or ($name -ne 'dxgi.dll' -and $hash -eq $hashByPath['host/winhttp.dll'])) {
            $known += $name
        } else {
            $other += "$name ($($hash.Substring(0,12)))"
        }
    }
    # Unrelated overlays can ship their own dxgi.dll. Never modify them.
    return @{ Name=($known -join '、'); Multiple=($known.Count -gt 1); Other=($other -join '、') }
}

function Assert-FriendHost([string]$ProxyPath, [switch]$Updating) {
    $doorstop = Join-Path $gameRoot 'doorstop_config.ini'
    $bep = Get-HostVersion 'BepInEx.Core','BepInEx.Unity.IL2CPP','BepInEx.Unity.Common','BepInEx.Preloader.Core'
    if ($bep.Version -ne [version]'6.0.0.0' -or $bep.Product -notmatch '^6\.0\.0-be\.\d+(\+[0-9a-f]+)?$') {
        throw "不支持当前加载器（BepInEx $($bep.Version)）。需要 BepInEx 6 IL2CPP x64，已保留原补丁。"
    }
    $build = $bep.Product.Split('+')[0]
    $interop = Get-HostVersion 'Il2CppInterop.Runtime','Il2CppInterop.Common','Il2CppInterop.Generator','Il2CppInterop.HarmonySupport'
    if ($build -eq '6.0.0-be.794') {
        if ($interop.Version -ne [version]'1.6.0.0' -or $interop.Product -notmatch '^1\.6\.0-ci\.1191(\+[0-9a-f]+)?$') {
            throw "BepInEx be.794 的 Il2CppInterop 版本不匹配（$($interop.Product)）。请用原补丁修复，已保留现有文件。"
        }
        # The 1.6 runtime requires this Windows assembly, absent in be.793.
        $null = Get-HostVersion 'TerraFX.Interop.Windows'
    } elseif ($interop.Version -lt [version]'1.5.1.0' -or $interop.Version -ge [version]'1.6.0.0') {
        throw "暂未适配 BepInEx $build 与 Il2CppInterop $($interop.Version) 的组合。请保留原补丁并反馈这段记录。"
    }
    $harmony = (Get-HostVersion '0Harmony').Version
    if ($harmony -lt [version]'2.10.2.0' -or $harmony.Major -ne 2) {
        throw "当前 Harmony 版本暂不支持（$harmony）。已保留原补丁。"
    }
    $entry = $doorstopEntry.Name
    if ($ProxyPath) {
        if ($entry -or (File-Sha256 $ProxyPath) -ne $hashByPath['host/winhttp.dll']) {
            throw '启动文件已变化，未恢复停用的加载器。'
        }
        $entry = 'winhttp.dll'
    }
    if (!$entry) {
        $reason = if ($doorstopEntry.Other) { "未识别 Doorstop 版本：$($doorstopEntry.Other)" }
                  else { '未找到启动文件 winhttp.dll、version.dll 或 dxgi.dll' }
        throw "$reason。BepInEx $build，Il2CppInterop $($interop.Version)。请反馈这段记录和现有插件的名称、版本或下载链接，无需删除文件。"
    }
    $general = Get-UpdateIni $doorstop 'General'
    $target = [IO.Path]::Combine($gameRoot, [string]$general.target_assembly)
    if ([IO.Path]::GetFullPath($target) -ne (Join-Path $gameRoot 'BepInEx\core\BepInEx.Unity.IL2CPP.dll')) {
        throw '现有插件加载器使用其他入口，已保留其配置。'
    }
    if ($general.enabled -ne 'true') { throw '现有 BepInEx 加载器已停用。请确认需要恢复全部插件并明确恢复加载器后再运行。' }
    # A missing key defaults to false. Keep existing installations updatable.
    if ($doorstopEntry.Multiple -and !$Updating -and $general.ContainsKey('ignore_disable_switch') -and
        $general.ignore_disable_switch -ne 'false') {
        throw "多个 Doorstop 入口（$entry）可能重复加载。首次安装已暂停，请保留原文件并反馈此记录（ignore_disable_switch）。"
    }
    $loader = Get-UpdateIni $doorstop 'Il2Cpp'
    foreach ($setting in @('coreclr_path', 'corlib_dir')) {
        $component = $loader[$setting]
        if (!$component) { throw "加载器缺少 $setting 运行路径。请用原补丁修复。" }
        if (![IO.Path]::IsPathRooted($component)) { $component = Join-Path $gameRoot $component }
        if ($setting -eq 'corlib_dir') { $component = Join-Path $component 'System.Private.CoreLib.dll' }
        if (!(Test-Path -LiteralPath $component -PathType Leaf)) {
            throw '现有插件加载器的运行组件不完整，已保留，请联系测试包提供者核对。'
        }
    }
    Write-Host "复用已有 BepInEx $build（$entry），保留公共组件和配置。"
}

function Install-Package {
if (!(Test-Path -LiteralPath (Join-Path $gameRoot 'fm.exe') -PathType Leaf)) {
    throw '请选择包含 fm.exe 的 Football Manager 27 游戏目录。'
}

$runtimeFiles = [Collections.Generic.List[string]]::new()
$hostFiles = [Collections.Generic.List[string]]::new()
$packed = @{}
$hashByPath = @{}
Write-Host '正在核对安装文件…'
foreach ($line in [IO.File]::ReadAllLines((Join-Path $PSScriptRoot 'FILES.sha256'))) {
    if ($line -notmatch '^([a-f0-9]{64})  (.+)$') { throw '文件清单格式不正确，请重新解压。' }
    $digest = $Matches[1]
    $relative = $Matches[2]
    Assert-PackRelative $relative
    if ($hashByPath.ContainsKey($relative)) { throw "文件清单路径重复：$relative" }
    $hashByPath[$relative] = $digest
    # Verify each payload ZIP as a whole. Open its entries only when copying them.
    if ($relative -match '^(runtime|host)/(.+)$') {
        $section, $name = $Matches[1], $Matches[2]
        $entry = $archives[$section].GetEntry($name)
        if (!$entry) { throw "组件压缩包缺少文件：$relative" }
        $packed[$relative] = $entry
        if ($section -eq 'runtime') { $runtimeFiles.Add($name) } else { $hostFiles.Add($name) }
    } elseif ((File-Sha256 (Join-Path $PSScriptRoot $relative)) -ne $digest) {
        throw "文件校验失败：$relative"
    }
}
if (!$runtimeFiles.Contains('run.py') -or !$runtimeFiles.Contains('python/pythonw.exe') -or !$runtimeFiles.Contains('卸载头像工具.exe') -or
    !$hostFiles.Contains('winhttp.dll') -or !$hashByPath.ContainsKey('plugin/Mymod.FM27.dll') -or !$hashByPath.ContainsKey('Update.ps1') -or
    !$hashByPath.ContainsKey('payload/host.zip') -or !$hashByPath.ContainsKey('payload/runtime.zip')) {
    throw '安装包不完整，请重新解压。'
}
. (Join-Path $PSScriptRoot 'Update.ps1')
$doorstopEntry = Find-Doorstop

$stamp = (File-Sha256 (Join-Path $PSScriptRoot 'FILES.sha256')) + "`n" + $gameRoot.ToUpperInvariant()
$prior = if ([IO.File]::Exists($marker)) { [IO.File]::ReadAllText($marker) } else { '' }
$retry = $prior -ceq ($stamp + "`nnew") -or $prior -ceq ($stamp + "`nexisting")
if ((Test-Path -LiteralPath $marker) -and !$retry) { throw "已有其他安装记录，已保留：$marker" }
if (!$retry -and ((Test-Path -LiteralPath $updateMarker) -or (Test-Path -LiteralPath $runtime) -or
    (Test-Path -LiteralPath $dllPath) -or (Test-Path -LiteralPath $cfgPath))) {
    Update-FriendInstall
    return
}
$proxy = Join-Path $gameRoot 'winhttp.dll'
$doorstop = Join-Path $gameRoot 'doorstop_config.ini'
$ownerText = "FM-Portrait-Studio-host-v1`n$gameRoot`n" + $hashByPath['host/winhttp.dll']
$restoreProxy = $false
$installHost = if ($retry) { $prior.EndsWith("`nnew") } else {
    !($doorstopEntry.Name -or (Test-Path -LiteralPath (Join-Path $gameRoot 'BepInEx')) -or
        (Test-Path -LiteralPath $proxy) -or (Test-Path -LiteralPath $doorstop))
}
if ($installHost) {
    if ($doorstopEntry.Name -and $doorstopEntry.Name -ne 'winhttp.dll') {
        throw '发现其他 Doorstop 入口，已停止上次安装。请保留文件并反馈安装记录。'
    }
    foreach ($relative in $hostFiles) {
        $to = Join-Path $gameRoot $relative
        if ((Test-Path -LiteralPath $to) -and (File-Sha256 $to) -ne $hashByPath["host/$relative"]) {
            throw "游戏目录中已有不同文件，未覆盖：$relative。请联系测试包提供者核对。"
        }
    }
} else {
    if (!$doorstopEntry.Name -and !(Test-UpdatePath $proxy $false) -and (Test-UpdatePath $parkedProxy $false) -and
        (Test-UpdatePath $ownerPath $false) -and [IO.File]::ReadAllText($ownerPath) -eq $ownerText -and
        (File-Sha256 $parkedProxy) -eq $hashByPath['host/winhttp.dll'] -and (Test-StockHost) -and !(Test-OtherPlugins)) {
        Assert-FriendHost $parkedProxy
        $restoreProxy = $true
    } else { Assert-FriendHost }
}

$plugins = Join-Path $gameRoot 'BepInEx\plugins'
if (Test-Path -LiteralPath $plugins -PathType Container) {
    $duplicates = @(Get-ChildItem -LiteralPath $plugins -File -Filter 'Mymod.FM27.dll' -Recurse -Force |
        Where-Object { $_.FullName -ne $dllPath } | ForEach-Object { $_.FullName })
    if ($duplicates.Count) { throw ("其他位置已有同名插件，请先核对：`n" + ($duplicates -join "`n")) }
}
$published = Test-Path -LiteralPath $dllPath
if ($published -and $retry -and $installHost) {
    foreach ($relative in $hostFiles) {
        if (!(Test-Path -LiteralPath (Join-Path $gameRoot $relative) -PathType Leaf)) {
            throw "安装组件缺失，保留本次记录供核对：$relative"
        }
    }
}
if ($published -and (!$retry -or (File-Sha256 $dllPath) -ne $hashByPath['plugin/Mymod.FM27.dll'])) {
    throw "已有同名插件，请先停用旧版并保留自己的配置和资料：$dllPath"
}
if ((Test-Path -LiteralPath $runtime) -and !$retry) {
    throw "测试版运行目录已存在，安装已停止：$runtime"
}
$configs = [ordered]@{}
$configs[$settings] = [ordered]@{enabled=$true; graphics_dir=$graphics} | ConvertTo-Json
$configs[$cfgPath] = "[Helper]`r`nProjectRoot = $runtime`r`nPythonExecutable = $pythonw`r`n"
if ($installHost) { $configs[$ownerPath] = $ownerText }
$hostConfig = Join-Path $gameRoot 'BepInEx\config\BepInEx.cfg'
if ($installHost -and !(Test-Path -LiteralPath $hostConfig)) {
    $configs[$hostConfig] = "[Logging.Console]`r`nEnabled = false`r`n"
}
foreach ($path in $configs.Keys) {
    if (Test-Path -LiteralPath $path) {
        if (!$retry -or [IO.File]::ReadAllText($path) -cne $configs[$path]) { throw "已有不同配置，已保留：$path" }
    } elseif ($published) { throw "安装配置缺失，未清除安装记录：$path" }
}
if ($retry) {
    foreach ($relative in $runtimeFiles) {
        $to = Join-Path $runtime $relative
        if ([IO.File]::Exists($to)) {
            if ((File-Sha256 $to) -ne $hashByPath["runtime/$relative"]) { throw "已有不同文件，已保留：$to" }
        } elseif ($published) { throw "已发布插件缺少后台文件：$to" }
    }
    if ($published -and ![IO.File]::Exists($python)) { throw "找不到已安装的 Python 环境：$python" }
}
Write-Host "游戏目录   $gameRoot"
Write-Host "资料与后台 $runtime"
Write-Host "头像目录   $graphics"
if (!$Install) {
    if ($published) { Write-Host '预检通过，已发布的插件和文件匹配。加 -Install 完成上次安装收尾。' }
    else { Write-Host '预检通过。实际游戏构建号请在游戏中核对；准备好后加 -Install 安装。' }
    return
}
if ([Diagnostics.Process]::GetProcessesByName('fm').Count) { throw '游戏正在运行。请先保存并正常退出 FM，再点安装。' }
# Older uninstallers could leave a stock loader and a partial ZIP without a plugin.
$unityCache = Get-UnityCache $installHost
if ($published) {
    Save-UnityCache $unityCache
    [IO.File]::Delete($marker)
    Write-Host '已核对插件、后台和配置，完成上次安装收尾。'
    return
}
if (!$retry) {
    $hostMode = if ($installHost) { 'new' } else { 'existing' }
    Publish-NewFile $marker ([Text.Encoding]::UTF8.GetBytes($stamp + "`n" + $hostMode))
}
Write-Host '正在安装自带运行组件…'
foreach ($relative in $runtimeFiles) {
    $to = Join-Path $runtime $relative
    if ($retry -and [IO.File]::Exists($to)) {
        if ((File-Sha256 $to) -ne $hashByPath["runtime/$relative"]) { throw "已有不同文件，已保留：$to" }
        continue
    }
    Publish-PackFile "runtime/$relative" $to
}
& $python -I -B -c 'import fmsave,backports.zstd;from PIL import Image;import sys;sys.path.insert(0,sys.argv[1]);from mymod.server import make_server;from mymod.saved_attributes import read_attribute_index' $runtime
if ($LASTEXITCODE -ne 0) { throw '后台模块或图片、存档依赖未能加载。' }
if ($installHost) {
    Write-Host '正在准备游戏插件组件…'
    foreach ($relative in $hostFiles) {
        if ($relative -eq 'winhttp.dll') { continue }
        $to = Join-Path $gameRoot $relative
        if (!(Test-Path -LiteralPath $to)) { Publish-PackFile "host/$relative" $to }
    }
}
Save-UnityCache $unityCache
foreach ($path in $configs.Keys) {
    if ($retry -and [IO.File]::Exists($path)) {
        if ([IO.File]::ReadAllText($path) -cne $configs[$path]) { throw "已有不同配置，已保留：$path" }
        continue
    }
    Publish-NewFile $path ([Text.Encoding]::UTF8.GetBytes($configs[$path]))
}
Assert-UpdateClosed
if ($installHost -and !(Test-Path -LiteralPath $proxy)) {
    Publish-PackFile 'host/winhttp.dll' $proxy
} elseif ($restoreProxy) {
    if ((Test-OtherPlugins) -or !(Test-StockHost) -or (File-Sha256 $parkedProxy) -ne $hashByPath['host/winhttp.dll']) {
        throw '加载器状态已变化，保留停用状态。请重新核对。'
    }
    [IO.File]::Move($parkedProxy, $proxy)
}
Publish-PackFile 'plugin/Mymod.FM27.dll' $dllPath
[IO.File]::Delete($marker)
Write-Host '安装完成。正常启动 FM，载入生涯后在球员页面打开“生成头像”。'
Write-Host '首次启动仍需生成游戏接口，请耐心等待。'
}

Add-Type -AssemblyName System.IO.Compression.FileSystem
$archives = @{}
$gate = New-Object Threading.Mutex($false, 'Local\FM27-Portraits-Native-Hotfix')
$entered = $false
try {
    try { $entered = $gate.WaitOne(0) } catch [Threading.AbandonedMutexException] { $entered = $true }
    if (!$entered) { throw '另一项影像室维护操作正在运行。' }
    foreach ($name in @('host', 'runtime')) {
        $archives[$name] = [IO.Compression.ZipFile]::OpenRead((Join-Path $PSScriptRoot "payload/$name.zip"))
    }
    Install-Package
    if ($Install) { Write-Host ('卸载时请双击：' + (Join-Path $runtime '卸载头像工具.exe')) }
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
} finally {
    foreach ($archive in $archives.Values) { $archive.Dispose() }
    if ($entered) { $gate.ReleaseMutex() }
    $gate.Dispose()
}
