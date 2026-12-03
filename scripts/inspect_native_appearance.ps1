param([string]$GameDir = $env:FM_GAME_DIR)
$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrWhiteSpace($GameDir)) { throw '请通过 -GameDir 或 FM_GAME_DIR 指定本机 FM27 游戏目录。' }
$loaderDir = Join-Path $GameDir 'BepInEx'
# Cecil reads PE metadata from disk. The FM assemblies are never loaded as code.
Add-Type -Path (Join-Path $loaderDir 'core/Mono.Cecil.dll')
$types = [ordered]@{
    'FM.UI' = @('FM.UI.NewGenPortraitManager', 'FM.UI.NewGenPortraitCacheEntry')
    'FM.Graphics' = @('FM.Graphics.Portraits.NewgenAppearance')
    'SI.Match' = @('SI.Match.FaceDetail', 'SI.Match.EyeColour', 'SI.Match.HairLength',
                   'SI.Match.FacialHairLength', 'SI.Match.SkinTone', 'SI.Match.HairColour')
}
foreach ($assembly in $types.Keys) {
    $path = Join-Path $loaderDir "interop/$assembly.dll"
    $module = [Mono.Cecil.ModuleDefinition]::ReadModule($path)
    try {
        foreach ($name in $types[$assembly]) {
            $type = $module.GetType($name)
            if ($null -eq $type) { throw "Missing metadata declaration: $name" }
            "$name  [$path]"
            $type.Methods | Where-Object Name -In 'GetIDFromResourceID','TryDecodeAppearance' |
                ForEach-Object { $_.FullName }
            $type.Properties | Where-Object Name -In 'm_entries','RequestedID','PortraitTexture','NewgenAppearanceDescription' |
                ForEach-Object { $_.FullName }
            $type.Fields | Where-Object { $_.Name -notmatch '^Native(Field|Method)InfoPtr|^value__$' } |
                ForEach-Object {
                    if ($_.HasConstant) { "$($_.Name)=$($_.Constant)" } else { $_.FullName }
                }
        }
    } finally { $module.Dispose() }
}
