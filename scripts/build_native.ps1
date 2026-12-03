param(
    [string]$GameDir = $env:FM_GAME_DIR,
    [ValidateSet('Mymod.FM27', 'Mymod.FM27.StartupSkip')]
    [string]$Project = 'Mymod.FM27'
)
$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($GameDir)) { throw '请通过 -GameDir 或 FM_GAME_DIR 指定本机 FM27 游戏目录。' }
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$env:DOTNET_CLI_HOME = Join-Path $projectRoot 'local\tools\dotnet-home'
$env:NUGET_PACKAGES = Join-Path $projectRoot 'local\tools\nuget'
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
$env:DOTNET_GENERATE_ASPNET_CERTIFICATE = 'false'
$dotnet = Join-Path $projectRoot 'local\tools\dotnet\dotnet.exe'
if (!(Test-Path -LiteralPath $dotnet)) { $dotnet = (Get-Command dotnet -ErrorAction Stop).Source }
& $dotnet build (Join-Path $projectRoot "native\$Project\$Project.csproj") -c Release "-p:GameDir=$GameDir"
exit $LASTEXITCODE
