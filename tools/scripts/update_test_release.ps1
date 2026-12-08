# Loaded by Install.ps1 after verification against the package manifest.
# All installation targets are derived from the selected game and standard Documents paths.

function Test-UpdatePath([string]$Path, [bool]$Directory) {
    $parent = [IO.Path]::GetDirectoryName($Path)
    if ($parent -and !(Test-UpdatePath $parent $true)) { return $false }
    try { $attributes = [IO.File]::GetAttributes($Path) }
    catch [IO.DirectoryNotFoundException] { return $false }
    catch [IO.FileNotFoundException] { return $false }
    if (($attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ([bool]($attributes -band [IO.FileAttributes]::Directory) -ne $Directory)) {
        throw "发现链接或文件类型不符，已停止：$Path"
    }
    return $true
}

function Get-UpdateIni([string]$Path, [string]$Section) {
    if (!(Test-UpdatePath $Path $false)) { throw "找不到配置：$Path" }
    $inside = $false
    $seen = $false
    $values = @{}
    foreach ($line in [IO.File]::ReadAllLines($Path)) {
        $value = $line.Trim()
        if (!$value -or $value.StartsWith('#') -or $value.StartsWith(';')) { continue }
        if ($value.StartsWith('[')) {
            if ($value -notmatch '^\[([^\]]+)\]\s*(?:[;#].*)?$') { throw "配置段名无效：$Path" }
            $inside = $Matches[1] -eq $Section
            if ($inside -and $seen) { throw "配置段重复：$Section" }
            if ($inside) { $seen = $true }
        } elseif ($inside -and $value -match '^([^=]+)=(.*)$') {
            $key = $Matches[1].Trim()
            $item = $Matches[2].Trim()
            if ($Section -eq 'General') { $item = ($item -split '[;#]',2)[0].Trim() }
            if ($values.ContainsKey($key)) { throw "配置项重复：$key" }
            $values[$key] = $item
        }
    }
    return $values
}

function Assert-UpdateOwner {
    if (!(Test-UpdatePath $runtime $true)) { throw '未找到标准朋友版运行目录。' }
    if (Test-UpdatePath (Join-Path $runtime '.fm27-portrait-uninstalling') $false) { throw '上次卸载尚未完成，请先完成卸载。' }
    $helper = Get-UpdateIni $cfgPath 'Helper'
    if (!$helper.ProjectRoot -or $helper.ProjectRoot.TrimEnd('\') -ne $runtime -or $helper.PythonExecutable -ne $pythonw) {
        throw '现有配置未绑定朋友测试版后台，已停止。'
    }
    $pluginRoot = Join-Path $gameRoot 'BepInEx\plugins'
    if (!(Test-UpdatePath $pluginRoot $true)) { throw '未找到朋友版插件目录。' }
    $pending = New-Object 'Collections.Generic.Stack[string]'
    $pending.Push($pluginRoot)
    while ($pending.Count) {
        foreach ($entry in [IO.Directory]::EnumerateFileSystemEntries($pending.Pop())) {
            $a = [IO.File]::GetAttributes($entry)
            $dir = [bool]($a -band [IO.FileAttributes]::Directory)
            $named = [IO.Path]::GetFileName($entry) -eq 'Mymod.FM27.dll'
            if (($dir -or $named) -and ($a -band [IO.FileAttributes]::ReparsePoint)) {
                throw "插件目录含链接，无法确认唯一的头像插件：$entry"
            }
            if ($named -and ($dir -or $entry -ne $dllPath)) { throw "其他位置已有同名插件：$entry" }
            if ($dir) { $pending.Push($entry) }
        }
    }
}

function Test-DisabledUpdateProof([string[]]$Allowed) {
    $root = Join-Path $gameRoot 'FM27-Portraits-Recovery'
    if (!(Test-UpdatePath $root $true)) { return $false }
    foreach ($run in [IO.Directory]::EnumerateDirectories($root)) {
        if ([IO.Path]::GetFileName($run) -notmatch '^(?:hotfix-)?\d{8}-\d{6}-[a-f0-9]{32}$' -or
            ([IO.File]::GetAttributes($run) -band [IO.FileAttributes]::ReparsePoint)) { continue }
        $record = Join-Path $run '操作记录.txt'
        if (!(Test-UpdatePath $record $false)) { continue }
        foreach ($line in [IO.File]::ReadLines($record)) {
            if ($line -notmatch '^(?:准备移动|已备份) BepInEx\\plugins\\Mymod\.FM27\\Mymod\.FM27\.dll → (\d{3,}-Mymod\.FM27\.dll\.disabled)$') { continue }
            $file = Join-Path $run $Matches[1]
            if ((Test-UpdatePath $file $false) -and $Allowed -contains (File-Sha256 $file)) { return $true }
        }
    }
    return $false
}

function Assert-UpdatePlugin([string[]]$Hashes) {
    $priorDll = Get-UpdateDigest $dllPath
    if ($priorDll) {
        if ($Hashes -notcontains $priorDll) { throw '现有头像插件与已知朋友版不符，未覆盖。' }
    } elseif (!(Test-DisabledUpdateProof $Hashes)) {
        throw '未找到已知活动插件或与本游戏对应的正式停用记录。'
    }
}

function Get-UpdateCatalog {
    $key = 'source/native/Mymod.Installer/KnownFiles.json'
    if (!$hashByPath.ContainsKey($key)) { throw '安装包缺少已知版本清单。' }
    $metadata = [IO.File]::ReadAllText((Join-Path $PSScriptRoot $key)) | ConvertFrom-Json
    $allowed = @{'plugin/Mymod.FM27.dll' = @($metadata.plugins)}
    foreach ($item in $metadata.runtime.PSObject.Properties) {
        Assert-PackRelative $item.Name
        if ($item.Name -match '^local(?:/|$)' -or $item.Name.StartsWith('.')) { throw '程序清单包含无效的程序路径。' }
        $allowed['runtime/'+$item.Name] = @($item.Value)
    }
    foreach ($relative in $runtimeFiles) {
        if ($relative -match '^local(?:/|$)' -or $relative.StartsWith('.')) { throw '程序清单包含无效的程序路径。' }
        $key = "runtime/$relative"
        if (!$allowed.ContainsKey($key)) { $allowed[$key] = @() }
        if ($allowed[$key] -notcontains $hashByPath[$key]) { $allowed[$key] += $hashByPath[$key] }
    }
    if ($allowed['plugin/Mymod.FM27.dll'] -notcontains $hashByPath['plugin/Mymod.FM27.dll']) { throw '新版插件清单与包不符。' }
    return $allowed
}

function Get-UpdateTarget([string]$Key) {
    if (!$allowed.ContainsKey($Key)) { throw '更新记录指向未登记文件。' }
    if ($Key -eq 'plugin/Mymod.FM27.dll') { return $dllPath }
    return Join-Path $runtime $Key.Substring(8)
}

function Get-UpdateDigest([string]$Path) {
    if (Test-UpdatePath $Path $false) { return File-Sha256 $Path }
    return ''
}

function Assert-UpdateClosed {
    if ([Diagnostics.Process]::GetProcessesByName('fm').Count) { throw 'FM 正在运行，请正常退出后再更新。' }
}

function Open-UpdateLock {
    # Before the first game launch the backend lock does not exist. Never create a personal file.
    $lockPath = Join-Path $runtime 'local/server.lock'
    if (!(Test-UpdatePath $lockPath $false)) { return }
    $stream = $null
    try {
        $stream = [IO.File]::Open($lockPath,[IO.FileMode]::Open,[IO.FileAccess]::ReadWrite,[IO.FileShare]::ReadWrite)
        $stream.Lock(0,1)
        return $stream
    } catch {
        if ($stream) { $stream.Dispose() }
        throw '影像室后台仍在使用资料或锁不可访问，请等待后台正常退出后再试。'
    }
}

function Get-UpdatePlan {
    $items = New-Object 'Collections.Generic.List[object]'
    $keys = @($runtimeFiles | ForEach-Object { 'runtime/'+$_ }) + $retired + @('plugin/Mymod.FM27.dll')
    foreach ($key in $keys) {
        $before = Get-UpdateDigest (Get-UpdateTarget $key)
        $after = if ($hashByPath.ContainsKey($key)) { $hashByPath[$key] } else { '' }
        # An unchanged plugin still needs a verified backup and withdrawal while its backend changes.
        if ($before -eq $after -and !($key -eq $pluginKey -and $items.Count)) { continue }
        if ($before -and $allowed[$key] -notcontains $before) { throw "现有文件已修改或属于其他版本，未覆盖：$key" }
        $items.Add([pscustomobject]@{key=$key; before=$before; after=$after})
    }
    return $items.ToArray()
}

function Get-UpdateStage([string]$Target, [int]$Index) {
    return Join-Path ([IO.Path]::GetDirectoryName($Target)) ('.fm27-update-'+$id+"-$Index.tmp")
}

function Get-UpdateBackup([int]$Index) { return Join-Path $folder ("{0:D4}.old" -f $Index) }

function Install-UpdateStep($Item, [int]$Index, [bool]$Undo) {
    $target = Get-UpdateTarget $Item.key
    $stage = Get-UpdateStage $target $Index
    $had = if ($Undo) { $Item.after } else { $Item.before }
    $wanted = if ($Undo) { $Item.before } else { $Item.after }
    $actual = Get-UpdateDigest $target
    if ($Undo -and (Test-UpdatePath $stage $false)) { [IO.File]::Delete($stage) }
    if ($actual -eq $wanted) { return }
    if ($Item.key -eq $pluginKey -and !$actual) { $had = '' }
    if ($actual -ne $had) { throw "文件在更新期间发生变化，未覆盖：$($Item.key)" }
    if (!$wanted) { [IO.File]::Delete($target); return }
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target)) | Out-Null
    $inputStream = if ($Undo) { [IO.File]::OpenRead((Get-UpdateBackup $Index)) } else { Open-PackStream $Item.key }
    try {
        $outputStream = [IO.File]::Open($stage,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
        try { $inputStream.CopyTo($outputStream); $outputStream.Flush($true) } finally { $outputStream.Dispose() }
    } finally { $inputStream.Dispose() }
    if ((File-Sha256 $stage) -ne $wanted) { throw "暂存文件核验失败：$($Item.key)" }
    if ((Get-UpdateDigest $target) -ne $had) { throw "目标文件在写入前发生变化：$($Item.key)" }
    if ($had) {
        # PowerShell 5.1 converts $null to an empty string for a .NET string argument.
        [IO.File]::Replace($stage,$target,[System.Management.Automation.Language.NullString]::Value)
    } else { [IO.File]::Move($stage,$target) }
}

function Undo-Update([switch]$Preview) {
    Assert-UpdateClosed
    $seen = @{}
    $backendChanged = $false
    $last = $items.Count - 1
    if ($last -lt 0 -or $items[$last].key -ne $pluginKey) { throw '更新记录缺少最后发布的插件凭据。' }
    for ($i=0; $i -lt $items.Count; $i++) {
        $item = $items[$i]
        $key = [string]$item.key
        $target = Get-UpdateTarget $key
        if ($seen.ContainsKey($key) -or ($key -ne $pluginKey -and $item.before -eq $item.after) -or
            ($item.before -and $allowed[$key] -notcontains $item.before) -or
            ($item.after -and $allowed[$key] -notcontains $item.after) -or
            (!$item.after -and $retired -notcontains $key)) { throw '上次更新记录含不受支持的文件变更，已停止。' }
        $seen[$key] = $true
        if ($item.before -and (Get-UpdateDigest (Get-UpdateBackup $i)) -ne $item.before) { throw "原版备份无法核验：$key" }
        $actual = Get-UpdateDigest $target
        if ($key -eq $pluginKey) {
            # No active DLL is the expected in-flight state. Prove its former identity first.
            if (!$item.before -and !(Test-DisabledUpdateProof $allowed[$pluginKey])) { throw '找不到原安装的正式停用凭据。' }
            if (!$actual) { continue }
        } elseif ($actual -ne $item.before) { $backendChanged = $true }
        if ($actual -ne $item.before -and $actual -ne $item.after) { throw "恢复遇到已被改动的文件，已保留：$key" }
    }
    if ($Preview) { Write-Host '检测到上次更新中断。点击安装将先恢复原版程序。'; return }
    $recoveryLock = $null
    try {
        if ($backendChanged) {
            Assert-UpdateClosed
            if (!$lock) { $recoveryLock = Open-UpdateLock }
            $live = Get-UpdateDigest $dllPath
            if ($live) {
                if ($live -ne $items[$last].before -and $live -ne $items[$last].after) { throw '恢复期间插件发生变化。' }
                [IO.File]::Delete($dllPath)
            }
        }
        for ($i=$last-1; $i -ge 0; $i--) {
            Assert-UpdateClosed
            if (!$lock -and !$recoveryLock) { $recoveryLock = Open-UpdateLock }
            Install-UpdateStep $items[$i] $i $true
        }
        Assert-UpdateClosed
        if (!$lock -and !$recoveryLock) { $recoveryLock = Open-UpdateLock }
        Install-UpdateStep $items[$last] $last $true
        [IO.File]::Delete($updateMarker)
    } finally { if ($recoveryLock) { $recoveryLock.Dispose() } }
    Write-Host '已恢复更新前的程序文件。'
}

function Read-UpdateJournal {
    $journal = [IO.File]::ReadAllText($updateMarker) | ConvertFrom-Json
    if ($journal.format -ne 1 -or $journal.game -ne $gameRoot -or $journal.runtime -ne $runtime -or
        $journal.id -cnotmatch '^\d{8}-\d{6}-[a-f0-9]{32}$' -or $journal.plan -notmatch '^[a-f0-9]{64}$') {
        throw '检测到不匹配的更新记录。请保留现有资料并核对所选游戏目录。'
    }
    return $journal
}

function Update-FriendInstall {
    Assert-UpdateOwner
    Assert-UpdateClosed
    $allowed = Get-UpdateCatalog
    $pluginKey = 'plugin/Mymod.FM27.dll'
    $obsolete = @('runtime/python/packages/PIL/_avif.cp313-win_amd64.pyd','runtime/python/packages/PIL/_imagingft.cp313-win_amd64.pyd')
    $retired = @($obsolete | Where-Object { !$hashByPath.ContainsKey($_) })
    $backupRoot = Join-Path $siRoot 'FM27 Portrait Backup'
    $null = Test-UpdatePath $backupRoot $true
    $lock = Open-UpdateLock
    try {
        if (Test-UpdatePath $updateMarker $false) {
            $journal = Read-UpdateJournal
            $id = $journal.id
            $folder = Join-Path $backupRoot ('update-'+$id)
            $planPath = Join-Path $folder 'programs.json'
            if ((Get-UpdateDigest $planPath) -ne $journal.plan) { throw '上次更新清单不完整，请保留程序备份。' }
            $plan = [IO.File]::ReadAllText($planPath) | ConvertFrom-Json
            $items = @($plan.items)
            if (!$items.Count) { throw '上次更新记录缺少待恢复文件。' }
            if (!$Install) { Undo-Update -Preview; return }
            Undo-Update
        }
        Assert-UpdatePlugin $allowed[$pluginKey]
        Assert-FriendHost
        $items = @(Get-UpdatePlan)
        if ($Install -and !$doorstopEntry.Multiple) { Save-UnityCache (Get-UnityCache $false) }
        if (!$items.Count) { Write-Host '程序已是当前版本，已核对完整性。'; return }
        Write-Host "识别到已有朋友版，须更新或修复 $($items.Count) 个程序文件。个人资料将保留。"
        if (!$Install) { Write-Host '预检通过。点击安装即可更新。'; return }
        $id = (Get-Date -Format 'yyyyMMdd-HHmmss')+'-'+[Guid]::NewGuid().ToString('N')
        $folder = Join-Path $backupRoot ('update-'+$id)
        if (Test-UpdatePath $folder $true) { throw '本次备份目录已存在，请重试。' }
        [IO.Directory]::CreateDirectory($folder) | Out-Null
        $preparing = New-Object 'Collections.Generic.List[string]'
        try {
            for ($i=0; $i -lt $items.Count; $i++) {
                $item = $items[$i]
                $target = Get-UpdateTarget $item.key
                if (Test-UpdatePath (Get-UpdateStage $target $i) $false) { throw '暂存位置已被占用，请重试。' }
                if ($item.before) {
                    $backup = Get-UpdateBackup $i
                    $preparing.Add($backup)
                    [IO.File]::Copy($target,$backup,$false)
                    if ((File-Sha256 $backup) -ne $item.before) { throw "备份核对失败：$($item.key)" }
                }
            }
            $planPath = Join-Path $folder 'programs.json'
            $preparing.Add($planPath)
            $plan = @{items=$items} | ConvertTo-Json -Depth 5
            Publish-NewFile $planPath ([Text.Encoding]::UTF8.GetBytes($plan))
            $journal = @{format=1;game=$gameRoot;runtime=$runtime;id=$id;plan=(File-Sha256 $planPath)} | ConvertTo-Json
            Publish-NewFile $updateMarker ([Text.Encoding]::UTF8.GetBytes($journal))
        } catch {
            if (!(Test-UpdatePath $updateMarker $false)) {
                foreach ($file in $preparing) { if (Test-UpdatePath $file $false) { [IO.File]::Delete($file) } }
                if (!([IO.Directory]::EnumerateFileSystemEntries($folder) | Select-Object -First 1)) { [IO.Directory]::Delete($folder) }
            }
            throw
        }
        try {
            Assert-UpdateClosed
            if (!$lock) { $lock = Open-UpdateLock }
            $originalDll = $items[-1].before
            if ((Get-UpdateDigest $dllPath) -ne $originalDll) { throw '准备备份后插件发生变化，已停止。' }
            if ($originalDll) { [IO.File]::Delete($dllPath) }
            for ($i=0; $i -lt $items.Count; $i++) {
                Assert-UpdateClosed
                if (!$lock) { $lock = Open-UpdateLock }
                Install-UpdateStep $items[$i] $i $false
            }
            [IO.File]::Delete($updateMarker)
        } catch {
            $reason = $_.Exception.Message
            try { Undo-Update } catch { throw "更新未完成，恢复记录已保留。请正常退出游戏，解决文件占用后再运行。$($_.Exception.Message)" }
            throw "更新未完成，已恢复原程序。$reason"
        }
        Write-Host "更新完成。原程序备份在 $folder 。可正常启动 FM。"
    } finally { if ($lock) { $lock.Dispose() } }
}
