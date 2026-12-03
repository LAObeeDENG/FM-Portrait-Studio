param([string]$GameDir = $env:FM_GAME_DIR)
$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($GameDir)) { throw '请通过 -GameDir 或 FM_GAME_DIR 指定本机 FM27 游戏目录。' }
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\src')).Path
$gameRoot = (Resolve-Path -LiteralPath $GameDir).Path
if ((Get-Process -Name fm -ErrorAction SilentlyContinue)) { throw '请先正常退出 FM。' }
if ((Split-Path $gameRoot -Leaf) -ne 'Football Manager 27') { throw '游戏目录不匹配。' }
$dll = Join-Path $projectRoot 'native\Mymod.FM27\bin\Release\net6.0\Mymod.FM27.dll'
$target = Join-Path $gameRoot 'BepInEx\plugins\Mymod.FM27\Mymod.FM27.dll'
$backupDir = Join-Path $projectRoot ('local\backups\native-plugin-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
$existed = Test-Path -LiteralPath $target
if ($existed) { Copy-Item -LiteralPath $target -Destination (Join-Path $backupDir 'Mymod.FM27.dll') }
$config = Join-Path $gameRoot 'BepInEx\config\local.mymod.fm27.cfg'
if (Test-Path -LiteralPath $config) { Copy-Item -LiteralPath $config -Destination (Join-Path $backupDir 'local.mymod.fm27.cfg') }
New-Item -ItemType Directory -Path (Split-Path $target -Parent) -Force | Out-Null
Copy-Item -LiteralPath $dll -Destination $target -Force
if (!(Test-Path -LiteralPath $config)) {
    @('[Helper]', ('ProjectRoot = ' + $projectRoot), '', '[Diagnostics]', ('EvidenceFile = ' + (Join-Path $projectRoot 'local\fm_native\events.jsonl'))) | Set-Content -LiteralPath $config -Encoding utf8
}
@{target=$target;source=$dll;existed=$existed;installed_sha256=(Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash;created_at=(Get-Date -Format o)} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $backupDir 'manifest.json') -Encoding utf8
Write-Output ('Installed Mymod.FM27.dll; backup: ' + $backupDir)
