param([string]$GameDir = $env:FM_GAME_DIR)
$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($GameDir)) { throw '请通过 -GameDir 或 FM_GAME_DIR 指定本机 FM27 游戏目录。' }
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\src')).Path
$gameRoot = (Resolve-Path -LiteralPath $GameDir).Path
$toolsDir = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\local\tools')).Path
$archive = Join-Path $toolsDir 'BepInEx-be760.zip'
if ((Get-Process -Name fm -ErrorAction SilentlyContinue)) { throw '请先保存并正常退出 FM，再安装宿主。' }
if ((Split-Path $gameRoot -Leaf) -ne 'Football Manager 27' -or !(Test-Path -LiteralPath (Join-Path $gameRoot 'fm.exe'))) { throw '不是已核对的 FM27 游戏目录。' }
$packageHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash
if ($packageHash -ne '9753b825578a3c3a31cc10067cd45a44a7bf56d3c34c4679e24d6adfd0fba8ea') { throw 'BepInEx 包校验不符。' }
if ((Test-Path -LiteralPath (Join-Path $gameRoot 'BepInEx')) -or (Test-Path -LiteralPath (Join-Path $gameRoot 'winhttp.dll'))) { throw '已有宿主或加载器，请使用已安装版本，勿重复覆盖。' }
$package = Join-Path $toolsDir ('.host-stage-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $package | Out-Null
try {
    Expand-Archive -LiteralPath $archive -DestinationPath $package
    $backupDir = Join-Path $projectRoot ('local\backups\native-host-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
    New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
    $entries = @()
    foreach ($file in Get-ChildItem -LiteralPath $package -File -Recurse -Force) {
        $relative = $file.FullName.Substring($package.Length + 1)
        if ($relative -eq 'changelog.txt') { continue }
        $destination = [IO.Path]::GetFullPath((Join-Path $gameRoot $relative))
        if (!$destination.StartsWith($gameRoot + '\', [StringComparison]::OrdinalIgnoreCase)) { throw '宿主路径越界。' }
        $existing = Test-Path -LiteralPath $destination
        $previousHash = $null
        if ($existing) {
            $old = Join-Path $backupDir ('original\' + $relative)
            New-Item -ItemType Directory -Path (Split-Path $old -Parent) -Force | Out-Null
            Copy-Item -LiteralPath $destination -Destination $old
            $previousHash = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash
        }
        $entries += [pscustomobject]@{ path=$relative; existed=$existing; before_sha256=$previousHash; installed_sha256=(Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash }
    }
    $manifest = [pscustomobject]@{ game_dir=$gameRoot; package_sha256=$packageHash; created_at=(Get-Date -Format o); files=$entries }
    $manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $backupDir 'manifest.json') -Encoding utf8
    foreach ($entry in $entries) {
        $destination = Join-Path $gameRoot $entry.path
        New-Item -ItemType Directory -Path (Split-Path $destination -Parent) -Force | Out-Null
        Copy-Item -LiteralPath (Join-Path $package $entry.path) -Destination $destination
    }
    Write-Output ('Installed official BepInEx be.760; manifest: ' + (Join-Path $backupDir 'manifest.json'))
} finally {
    $resolvedPackage = (Resolve-Path -LiteralPath $package).Path
    if ($resolvedPackage -eq $package -and (Split-Path $resolvedPackage -Parent) -eq $toolsDir) {
        Remove-Item -LiteralPath $resolvedPackage -Recurse -Force
    }
}
