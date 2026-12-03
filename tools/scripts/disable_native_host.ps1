param([string]$GameDir = $env:FM_GAME_DIR)
$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($GameDir)) { throw '请通过 -GameDir 或 FM_GAME_DIR 指定本机 FM27 游戏目录。' }
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\src')).Path
$gameRoot = (Resolve-Path -LiteralPath $GameDir).Path
if ((Get-Process -Name fm -ErrorAction SilentlyContinue)) { throw '请保存并正常退出 FM 后再停用。' }
if ((Split-Path $gameRoot -Leaf) -ne 'Football Manager 27') { throw '不是 FM27 目录。' }
$loader = Join-Path $gameRoot 'winhttp.dll'
$officialLoaderHash = '8c6cdbc38836dee87e3368f5de1994d7c0ccebf29e4ce7aba3c0981f9375412c'
if (!(Test-Path -LiteralPath $loader)) { Write-Output 'Loader already disabled.'; exit 0 }
if ((Get-FileHash -LiteralPath $loader -Algorithm SHA256).Hash -ne $officialLoaderHash) { throw '加载器被其他软件修改，未移动文件。' }
$destination = Join-Path $projectRoot ('local\backups\disabled-native-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $destination -Force | Out-Null
# Both absolute paths are fixed under the explicitly named game/project directories.
Move-Item -LiteralPath $loader -Destination (Join-Path $destination 'winhttp.dll')
@{game_dir=$gameRoot;disabled_loader=$loader;stored_in=$destination;created_at=(Get-Date -Format o)} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $destination 'manifest.json') -Encoding utf8
Write-Output 'BepInEx automatic loading is disabled. Generated bindings and plugin files remain inactive; saves and game binaries were not changed.'
