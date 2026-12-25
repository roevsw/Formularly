#requires -Version 5.1
# Shared helpers for the Windows installer scripts.
# Dot-source this file from install.ps1, uninstall.ps1 and verify.ps1.

Set-StrictMode -Version Latest

$script:FormularlyClsid = '{14209B92-0A1B-571E-AF61-84383679BB38}'
$script:FormularlyProgId = 'Formularly.Equation'
$script:FormularlyClassesRoot = 'HKCU:\Software\Classes'
$script:FormularlyMachineClassesRoot = 'HKLM:\Software\Classes'
$script:FormularlyWow6432Node = 'WOW6432Node'
$script:FormularlyUninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Formularly'
$script:FormularlyMachineUninstallKey = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Formularly'

function Join-FormularlyRegistryPath {
    param(
        [Parameter(Mandatory = $true)][string]$Base,
        [Parameter(Mandatory = $true)][string]$Child
    )
    $parent = $Base.Trim().TrimEnd('\')
    $leaf = $Child.Trim().TrimStart('\')
    if (-not $leaf) { return $parent }
    return [string]::Concat($parent, '\', $leaf)
}

function Join-FormularlyPath {
    param(
        [Parameter(Mandatory = $true)][string]$Base,
        [Parameter(Mandatory = $true)][string]$Child
    )
    $normalizedBase = $Base.TrimEnd('\', '/')
    $normalizedChild = $Child.TrimStart('\', '/').Replace('/', '\')
    if ($normalizedBase -match '^[A-Za-z]:' -or $normalizedBase.StartsWith('\\')) {
        if (-not $normalizedChild) { return $normalizedBase }
        return ($normalizedBase + '\' + $normalizedChild)
    }
    if (-not $Child) { return $Base }
    return [System.IO.Path]::Combine($Base, $Child)
}

function Get-FormularlyClassesRoot {
    param([ValidateSet('User', 'Machine')][string]$Scope = 'User')
    if ($Scope -eq 'Machine') { return $script:FormularlyMachineClassesRoot }
    return $script:FormularlyClassesRoot
}

function Get-FormularlyUninstallRoot {
    param([ValidateSet('User', 'Machine')][string]$Scope = 'User')
    if ($Scope -eq 'Machine') { return $script:FormularlyMachineUninstallKey }
    return $script:FormularlyUninstallKey
}

function Get-FormularlyRegistryView {
    if ([System.Environment]::Is64BitOperatingSystem) {
        return [Microsoft.Win32.RegistryView]::Registry64
    }
    return [Microsoft.Win32.RegistryView]::Default
}

function Split-FormularlyRegistryLocation {
    param([Parameter(Mandatory = $true)][string]$Key)
    $canonical = ConvertTo-FormularlyRegistryKey -Key $Key
    $trimmed = $canonical.TrimEnd('\')
    $hive = ''
    $subKey = ''
    if ($trimmed.Equals('HKCU:', [System.StringComparison]::OrdinalIgnoreCase)) {
        $hive = 'HKCU'
    } elseif ($trimmed.StartsWith('HKCU:\', [System.StringComparison]::OrdinalIgnoreCase)) {
        $hive = 'HKCU'
        $subKey = $trimmed.Substring(6).TrimStart('\')
    } elseif ($trimmed.Equals('HKLM:', [System.StringComparison]::OrdinalIgnoreCase)) {
        $hive = 'HKLM'
    } elseif ($trimmed.StartsWith('HKLM:\', [System.StringComparison]::OrdinalIgnoreCase)) {
        $hive = 'HKLM'
        $subKey = $trimmed.Substring(6).TrimStart('\')
    } else {
        throw ('Unsupported registry key "' + $Key + '": expected HKCU:\\ or HKLM:\\.')
    }
    return @{ Hive = $hive; SubKey = $subKey; Canonical = $canonical }
}

function Open-FormularlyRegistryBaseKey {
    param([ValidateSet('HKCU', 'HKLM')][string]$Hive)
    if (-not (Test-FormularlyIsWindows)) {
        throw 'The Windows registry is only available on Windows.'
    }
    $hiveCode = [Microsoft.Win32.RegistryHive]::CurrentUser
    if ($Hive -eq 'HKLM') { $hiveCode = [Microsoft.Win32.RegistryHive]::LocalMachine }
    $view = Get-FormularlyRegistryView
    return [Microsoft.Win32.RegistryKey]::OpenBaseKey($hiveCode, $view)
}

function Write-FormularlyRegistryValue {
    param(
        [Parameter(Mandatory = $true)][string]$Key,
        [AllowEmptyString()][string]$Name = '',
        [AllowNull()][object]$Value = '',
        [ValidateSet('String', 'DWord', 'ExpandString')][string]$Kind = 'String'
    )
    $location = Split-FormularlyRegistryLocation -Key $Key
    $base = $null
    $sub = $null
    try {
        $base = Open-FormularlyRegistryBaseKey -Hive $location.Hive
        $sub = $base.CreateSubKey($location.SubKey)
        if ($null -eq $sub) {
            throw ('Could not create registry key "' + $location.Canonical + '".')
        }
        $valueName = $Name
        if ($valueName -eq '(default)') { $valueName = '' }
        $registryKind = [Microsoft.Win32.RegistryValueKind]::String
        $stored = [string]$Value
        if ($Kind -eq 'DWord') {
            $registryKind = [Microsoft.Win32.RegistryValueKind]::DWord
            $stored = [int]$Value
        } elseif ($Kind -eq 'ExpandString') {
            $registryKind = [Microsoft.Win32.RegistryValueKind]::ExpandString
        }
        if ($null -eq $Value) { $stored = $null }
        $sub.SetValue($valueName, $stored, $registryKind)
        $actual = $sub.GetValue($valueName, $null, [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
        if ($null -eq $actual -and $null -ne $stored) {
            throw ('Registry value was not written: ' + $location.Canonical + ' [' + $valueName + ']')
        }
        if ($null -ne $actual -and [string]$actual -ne [string]$stored) {
            throw ('Registry value differs after writing: ' + $location.Canonical + ' [' + $valueName + ']')
        }
    } catch {
        $detail = Get-FormularlyErrorMessage -ErrorRecord $_
        throw ('Could not write registry value "' + $Key + '" [' + $Name + ']: ' + $detail)
    } finally {
        if ($null -ne $sub) { $sub.Dispose() }
        if ($null -ne $base) { $base.Dispose() }
    }
}

function Read-FormularlyRegistryValue {
    param(
        [Parameter(Mandatory = $true)][string]$Key,
        [AllowEmptyString()][string]$Name = ''
    )
    $location = Split-FormularlyRegistryLocation -Key $Key
    $base = $null
    $sub = $null
    try {
        $base = Open-FormularlyRegistryBaseKey -Hive $location.Hive
        if (-not $location.SubKey) { return $null }
        $sub = $base.OpenSubKey($location.SubKey, $false)
        if ($null -eq $sub) { return $null }
        $valueName = $Name
        if (-not $valueName -or $valueName -eq '(default)') { $valueName = '' }
        return $sub.GetValue($valueName, $null, [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
    } finally {
        if ($null -ne $sub) { $sub.Dispose() }
        if ($null -ne $base) { $base.Dispose() }
    }
}

function Remove-FormularlyRegistryKey {
    param([Parameter(Mandatory = $true)][string]$Key)
    $location = Split-FormularlyRegistryLocation -Key $Key
    if (-not $location.SubKey) {
        throw ('Refusing to delete registry hive root "' + $Key + '".')
    }
    $base = $null
    try {
        $base = Open-FormularlyRegistryBaseKey -Hive $location.Hive
        $base.DeleteSubKeyTree($location.SubKey, $false)
    } finally {
        if ($null -ne $base) { $base.Dispose() }
    }
}

function Get-FormularlyErrorMessage {
    param([AllowNull()]$ErrorRecord)
    if ($null -eq $ErrorRecord) { return 'Unknown error.' }
    $messages = New-Object System.Collections.Generic.List[string]
    $exception = $null
    if ($ErrorRecord -is [System.Management.Automation.ErrorRecord]) {
        $exception = $ErrorRecord.Exception
    } elseif ($ErrorRecord -is [System.Exception]) {
        $exception = $ErrorRecord
    }
    while ($null -ne $exception) {
        if ($exception.Message -and -not $messages.Contains([string]$exception.Message)) {
            [void]$messages.Add([string]$exception.Message)
        }
        $exception = $exception.InnerException
    }
    if ($messages.Count -eq 0) {
        $text = [string]$ErrorRecord
        if (-not $text) { $text = 'Unknown error.' }
        return $text
    }
    return ($messages -join ' -> ')
}

function Write-FormularlyFailure {
    param(
        [AllowNull()]$ErrorRecord,
        [string]$LogFile = ''
    )
    $message = 'error: Formularly: ' + (Get-FormularlyErrorMessage -ErrorRecord $ErrorRecord)
    [Console]::Error.WriteLine($message)
    if ($LogFile) {
        try {
            $full = [System.IO.Path]::GetFullPath($LogFile)
            $parent = [System.IO.Path]::GetDirectoryName($full)
            if ($parent -and -not [System.IO.Directory]::Exists($parent)) {
                [void][System.IO.Directory]::CreateDirectory($parent)
            }
            $line = (Get-Date).ToString('o') + ' ' + $message + [Environment]::NewLine
            [System.IO.File]::AppendAllText($full, $line, (New-Object System.Text.UTF8Encoding($false)))
        } catch {
        }
    }
    return $message
}

function Get-FormularlyUserDataDir {
    param([string]$DataDir = '')
    if ($DataDir) { return [System.IO.Path]::GetFullPath($DataDir) }
    if ($env:LOCALAPPDATA) {
        return [System.IO.Path]::Combine($env:LOCALAPPDATA, 'Formularly')
    }
    return ''
}

function Get-FormularlyUserDataFolders {
    return @('ole', 'runtime', 'certificates')
}

function Assert-FormularlyUserDataDir {
    param([Parameter(Mandatory = $true)][string]$Path)
    $full = [System.IO.Path]::GetFullPath($Path).TrimEnd('\', '/')
    if (-not $full) { throw 'Refusing to remove an empty data folder path.' }
    $name = [System.IO.Path]::GetFileName($full)
    if ($name -notin @('Formularly', 'formularly')) {
        throw ('Refusing to remove "' + $full + '": the folder is not Formularly''s own data folder.')
    }
    $root = [System.IO.Path]::GetPathRoot($full)
    if ($root -and $full.TrimEnd('\', '/').Equals($root.TrimEnd('\', '/'), [System.StringComparison]::OrdinalIgnoreCase)) {
        throw ('Refusing to remove "' + $full + '": the filesystem root is not a Formularly data folder.')
    }
    $protected = @()
    $candidates = @($env:USERPROFILE, $env:HOME, $env:LOCALAPPDATA, $env:APPDATA, $env:ProgramData, $env:ProgramFiles)
    foreach ($candidate in $candidates) {
        if (-not $candidate) { continue }
        try { $protected += [System.IO.Path]::GetFullPath($candidate).TrimEnd('\', '/') } catch { }
    }
    foreach ($item in $protected) {
        if ($item -and $full.Equals($item, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw ('Refusing to remove "' + $full + '": that shared folder is not a Formularly data folder.')
        }
    }
    if ([System.IO.File]::Exists($full)) {
        throw ('Refusing to remove "' + $full + '": the path is a file.')
    }
    if ([System.IO.Directory]::Exists($full)) {
        $attributes = [System.IO.File]::GetAttributes($full)
        if (($attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw ('Refusing to remove "' + $full + '": the folder is a link or junction.')
        }
    }
    return $full
}

function Get-FormularlyUserDataExisting {
    param([string]$DataDir = '')
    $existing = @()
    $base = Get-FormularlyUserDataDir -DataDir $DataDir
    if (-not $base) { return $existing }
    foreach ($name in @(Get-FormularlyUserDataFolders)) {
        $candidate = [System.IO.Path]::Combine($base, $name)
        if ([System.IO.Directory]::Exists($candidate)) { $existing += $candidate }
    }
    return $existing
}

function Remove-FormularlyUserData {
    param(
        [string]$DataDir = '',
        [switch]$ValidateOnly,
        [int]$Attempts = 6,
        [int]$RetryDelayMilliseconds = 250
    )
    $base = Get-FormularlyUserDataDir -DataDir $DataDir
    if (-not $base) { return @() }
    $validatedBase = Assert-FormularlyUserDataDir -Path $base
    $targets = @()
    foreach ($name in @(Get-FormularlyUserDataFolders)) {
        $candidate = [System.IO.Path]::Combine($validatedBase, $name)
        if ([System.IO.Directory]::Exists($candidate)) {
            $attributes = [System.IO.File]::GetAttributes($candidate)
            if (($attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
                throw ('Refusing to remove "' + $candidate + '": the folder is a link or junction.')
            }
            $targets += $candidate
        }
    }
    if ($ValidateOnly) { return $targets }
    if ($Attempts -lt 1) { $Attempts = 1 }
    if ($RetryDelayMilliseconds -lt 0) { $RetryDelayMilliseconds = 0 }
    foreach ($target in $targets) {
        $lastError = $null
        $removed = $false
        for ($attempt = 1; $attempt -le $Attempts; $attempt++) {
            try {
                if ([System.IO.Directory]::Exists($target)) {
                    [System.IO.Directory]::Delete($target, $true)
                }
                $lastError = $null
            } catch {
                $lastError = $_
            }
            if (-not [System.IO.Directory]::Exists($target)) {
                $removed = $true
                break
            }
            if ($attempt -lt $Attempts -and $RetryDelayMilliseconds -gt 0) {
                Start-Sleep -Milliseconds $RetryDelayMilliseconds
            }
        }
        if (-not $removed) {
            $reason = ''
            if ($null -ne $lastError) { $reason = Get-FormularlyErrorMessage -ErrorRecord $lastError }
            if (-not $reason) { $reason = 'the folder is still there after deletion.' }
            throw ('Could not remove Formularly data folder "' + $target + '": ' + $reason + ' Close Formularly and try again, or delete the folder yourself.')
        }
    }
    if ([System.IO.Directory]::Exists($validatedBase)) {
        $entries = @([System.IO.Directory]::GetFileSystemEntries($validatedBase))
        if ($entries.Count -eq 0) {
            $parentError = $null
            try {
                [System.IO.Directory]::Delete($validatedBase, $false)
            } catch {
                $parentError = $_
            }
            if ([System.IO.Directory]::Exists($validatedBase)) {
                $parentReason = ''
                if ($null -ne $parentError) { $parentReason = Get-FormularlyErrorMessage -ErrorRecord $parentError }
                if (-not $parentReason) { $parentReason = 'the folder is still there after removal.' }
                throw ('Could not remove Formularly data folder "' + $validatedBase + '": ' + $parentReason + ' Close Formularly and try again, or delete the folder yourself.')
            }
        }
    }
    return $targets
}


function Get-FormularlyLegacyUserInstallation {
    param(
        [AllowEmptyString()][string]$LocalAppData = '',
        [switch]$SkipRegistry
    )
    $report = @{
        installDir = ''
        folderExists = $false
        isFormularlyInstallation = $false
        registrationPresent = $false
        registryRoots = @()
        detected = $false
    }
    $base = ''
    if ($LocalAppData) {
        $base = [System.IO.Path]::GetFullPath($LocalAppData)
    } elseif ($env:LOCALAPPDATA) {
        $base = [System.IO.Path]::GetFullPath($env:LOCALAPPDATA)
    } elseif (Test-FormularlyIsWindows) {
        $candidate = [Environment]::GetFolderPath('LocalApplicationData')
        if ($candidate) { $base = [System.IO.Path]::GetFullPath($candidate) }
    }
    if ($base) {
        $dir = [System.IO.Path]::Combine($base, 'Programs', 'Formularly')
        $report['installDir'] = $dir
        $report['folderExists'] = Test-Path -LiteralPath $dir -PathType Container
        if ($report['folderExists']) {
            $report['isFormularlyInstallation'] = Test-FormularlyInstallDir -Path $dir
        }
    }
    if (-not $SkipRegistry -and (Test-FormularlyIsWindows)) {
        $present = @()
        foreach ($root in @(Get-FormularlyRegistryRoots -Scope 'User')) {
            if (Test-Path -LiteralPath $root) { $present += [string]$root }
        }
        $report['registryRoots'] = @($present)
        $report['registrationPresent'] = ($present.Count -gt 0)
    }
    $report['detected'] = [bool]($report['folderExists'] -or $report['registrationPresent'])
    return $report
}

function Remove-FormularlyLegacyUserRegistration {
    param([switch]$ValidateOnly)
    $validated = @()
    $removed = @()
    foreach ($root in @(Get-FormularlyRegistryRoots -Scope 'User')) {
        $canonical = Assert-FormularlyRegistryRoot -Key ([string]$root)
        $validated += $canonical
        if ($ValidateOnly) { continue }
        if (-not (Test-FormularlyIsWindows)) { continue }
        $location = Split-FormularlyRegistryLocation -Key $canonical
        if ($location.Hive -ne 'HKCU' -or -not $location.SubKey) { continue }
        $base = $null
        $existing = $null
        try {
            $base = Open-FormularlyRegistryBaseKey -Hive 'HKCU'
            $existing = $base.OpenSubKey($location.SubKey, $false)
            if ($null -eq $existing) { continue }
            $existing.Dispose()
            $existing = $null
            $base.DeleteSubKeyTree($location.SubKey, $false)
            $removed += $canonical
        } finally {
            if ($null -ne $existing) { $existing.Dispose() }
            if ($null -ne $base) { $base.Dispose() }
        }
    }
    return @{ validated = @($validated); removed = @($removed) }
}

function Get-FormularlyVersion {
    param([Parameter(Mandatory = $true)][string]$SourceRoot)
    $core = Join-Path $SourceRoot 'native\crates\formularly-core\src\lib.rs'
    if (-not (Test-Path -LiteralPath $core)) {
        $core = Join-Path $SourceRoot 'native/crates/formularly-core/src/lib.rs'
    }
    if (-not (Test-Path -LiteralPath $core)) {
        throw ("Cannot find formularly-core/src/lib.rs under " + $SourceRoot)
    }
    $text = [System.IO.File]::ReadAllText($core)
    $m = [regex]::Match($text, 'PRODUCT_VERSION\s*:\s*&str\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+)"')
    if (-not $m.Success) { throw 'Cannot read PRODUCT_VERSION from formularly-core/src/lib.rs' }
    return $m.Groups[1].Value
}

function Get-FormularlySourceRoot {
    param([string]$Start = '')
    if ($Start) {
        $candidate = [System.IO.Path]::GetFullPath($Start)
    } else {
        $candidate = [System.IO.Path]::GetFullPath($PSScriptRoot)
    }
    while ($candidate) {
        $lib = Join-Path $candidate 'native/crates/formularly-core/src/lib.rs'
        $app = Join-Path $candidate 'app/index.html'
        if ((Test-Path -LiteralPath $lib) -and (Test-Path -LiteralPath $app)) {
            return $candidate
        }
        $parent = [System.IO.Path]::GetDirectoryName($candidate)
        if (-not $parent -or $parent -eq $candidate) { break }
        $candidate = $parent
    }
    if ($env:FORMULARLY_SOURCE) {
        $envCandidate = [System.IO.Path]::GetFullPath($env:FORMULARLY_SOURCE)
        if (Test-Path -LiteralPath (Join-Path $envCandidate 'app/index.html')) { return $envCandidate }
    }
    throw 'Cannot find the Formularly checkout; pass -SourceDir or set FORMULARLY_SOURCE.'
}

function Find-FormularlyExecutable {
    param(
        [Parameter(Mandatory = $true)][string]$SourceRoot,
        [string]$Binary = '',
        [string]$Name = 'formularly.exe'
    )
    if ($Binary) {
        if (-not (Test-Path -LiteralPath $Binary)) { throw ("Executable not found: " + $Binary) }
        return [System.IO.Path]::GetFullPath($Binary)
    }
    $envName = 'FORMULARLY_BINARY'
    if ($Name -eq 'formularly-desktop.exe') { $envName = 'FORMULARLY_DESKTOP_BINARY' }
    elseif ($Name -eq 'formularly-console.exe') { $envName = 'FORMULARLY_CONSOLE_BINARY' }
    elseif ($Name -eq 'formularly_uninstall_ca.dll') { $envName = 'FORMULARLY_REMOVE_DATA_BINARY' }
    elseif ($Name -eq 'formularly-window.exe') { $envName = 'FORMULARLY_WINDOW_BINARY' }
    $override = [Environment]::GetEnvironmentVariable($envName)
    if ($override -and (Test-Path -LiteralPath $override)) {
        return [System.IO.Path]::GetFullPath($override)
    }
    $linuxName = $Name -replace '\.exe$', ''
    $candidates = @(
        (Join-Path $SourceRoot ('target/release/' + $Name)),
        (Join-Path $SourceRoot ('native/target/release/' + $Name)),
        (Join-Path $SourceRoot ('dist/windows-x64/' + $Name)),
        (Join-Path $SourceRoot ('dist/' + $Name)),
        (Join-Path $SourceRoot ('native/target/release/' + $linuxName))
    )
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate) { return [System.IO.Path]::GetFullPath($candidate) }
    }
    return ''
}

function Test-FormularlyIsWindows {
    return ([System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Win32NT)
}

function ConvertTo-FormularlyQuotedArgument {
    param([AllowEmptyString()][string]$Value = '')
    if ($null -eq $Value) { return '""' }
    if ($Value.Length -eq 0) { return '""' }
    if ($Value -notmatch '[\s"]') { return $Value }
    $builder = New-Object System.Text.StringBuilder
    [void]$builder.Append('"')
    $backslashes = 0
    foreach ($character in $Value.ToCharArray()) {
        if ($character -eq '\') {
            $backslashes++
            continue
        }
        if ($character -eq '"') {
            [void]$builder.Append('\', ($backslashes * 2) + 1)
            [void]$builder.Append('"')
            $backslashes = 0
            continue
        }
        if ($backslashes -gt 0) {
            [void]$builder.Append('\', $backslashes)
            $backslashes = 0
        }
        [void]$builder.Append($character)
    }
    if ($backslashes -gt 0) {
        [void]$builder.Append('\', $backslashes * 2)
    }
    [void]$builder.Append('"')
    return $builder.ToString()
}

function Invoke-FormularlyProcess {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$ArgumentList = @(),
        [string]$WorkingDirectory = ''
    )
    $quotedArguments = @()
    foreach ($argument in @($ArgumentList)) {
        $quotedArguments += @(ConvertTo-FormularlyQuotedArgument -Value $argument)
    }
    $startInfo = New-Object System.Diagnostics.ProcessStartInfo
    $startInfo.UseShellExecute = $false
    $startInfo.CreateNoWindow = $true
    $startInfo.RedirectStandardOutput = $true
    $startInfo.RedirectStandardError = $true
    $extension = [System.IO.Path]::GetExtension($FilePath).ToLowerInvariant()
    if ((Test-FormularlyIsWindows) -and ($extension -eq '.cmd' -or $extension -eq '.bat')) {
        $commandLine = ConvertTo-FormularlyQuotedArgument -Value $FilePath
        if ($quotedArguments.Count -gt 0) {
            $commandLine = $commandLine + ' ' + ($quotedArguments -join ' ')
        }
        $comspec = $env:ComSpec
        if (-not $comspec) { $comspec = 'cmd.exe' }
        $startInfo.FileName = $comspec
        $startInfo.Arguments = '/d /s /c "' + $commandLine + '"'
    } else {
        $startInfo.FileName = $FilePath
        $startInfo.Arguments = ($quotedArguments -join ' ')
    }
    if ($WorkingDirectory) { $startInfo.WorkingDirectory = $WorkingDirectory }
    $process = New-Object System.Diagnostics.Process
    $process.StartInfo = $startInfo
    try {
        [void]$process.Start()
        $stdoutTask = $process.StandardOutput.ReadToEndAsync()
        $stderrTask = $process.StandardError.ReadToEndAsync()
        $process.WaitForExit()
        $stdout = [string]$stdoutTask.Result
        $stderr = [string]$stderrTask.Result
        return [pscustomobject]@{
            ExitCode = [int]$process.ExitCode
            StdOut = $stdout
            StdErr = $stderr
        }
    } finally {
        $process.Dispose()
    }
}

function Test-FormularlyIsElevated {
    if (-not (Test-FormularlyIsWindows)) { return $false }
    try {
        $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
        $principal = New-Object -TypeName System.Security.Principal.WindowsPrincipal -ArgumentList $identity
        return $principal.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)
    } catch {
        return $false
    }
}

function Resolve-FormularlyInstallDir {
    param([string]$InstallDir = '', [switch]$MachineWide)
    if ($InstallDir) {
        if ($InstallDir -match '^[A-Za-z]:[\\/]' -or $InstallDir.StartsWith('\\')) {
            return $InstallDir.TrimEnd('\', '/')
        }
        return [System.IO.Path]::GetFullPath($InstallDir)
    }
    if ($MachineWide) {
        $programFiles = $env:ProgramFiles
        if (-not $programFiles) { $programFiles = $env:ProgramW6432 }
        if (-not $programFiles) { $programFiles = 'C:\Program Files' }
        return (Join-FormularlyPath -Base $programFiles -Child 'Formularly')
    }
    if ($env:LOCALAPPDATA) {
        return [System.IO.Path]::Combine($env:LOCALAPPDATA, 'Programs', 'Formularly')
    }
    return [System.IO.Path]::Combine($HOME, '.local', 'share', 'Formularly')
}

function New-FormularlyClassRegistryEntries {
    param(
        [Parameter(Mandatory = $true)][string]$ClassesRoot,
        [Parameter(Mandatory = $true)][string]$ExePath
    )
    $exe = '"' + $ExePath + '"'
    $progIdKey = Join-FormularlyRegistryPath -Base $ClassesRoot -Child $script:FormularlyProgId
    $clsidKey = Join-FormularlyRegistryPath -Base $ClassesRoot -Child ('CLSID\' + $script:FormularlyClsid)
    $formats = @(
        'Formularly Equation Data',
        'Formularly Equation',
        'CF_METAFILEPICT',
        'CF_ENHMETAFILE',
        'CF_UNICODETEXT',
        'LaTeX'
    )
    $entries = @(
        @{ Key = $progIdKey; Name = ''; Value = 'Formularly Equation' },
        @{ Key = (Join-FormularlyRegistryPath -Base $progIdKey -Child 'CLSID'); Name = ''; Value = $script:FormularlyClsid },
        @{ Key = (Join-FormularlyRegistryPath -Base $progIdKey -Child 'Insertable'); Name = ''; Value = '' },
        @{ Key = (Join-FormularlyRegistryPath -Base $progIdKey -Child 'DefaultIcon'); Name = ''; Value = ($exe + ',0') },
        @{ Key = (Join-FormularlyRegistryPath -Base $progIdKey -Child 'shell\open\command'); Name = ''; Value = ($exe + ' --open-object "%1"') },
        @{ Key = (Join-FormularlyRegistryPath -Base $progIdKey -Child 'Protocol\StdFileEditing\Server'); Name = ''; Value = $exe },
        @{ Key = (Join-FormularlyRegistryPath -Base $progIdKey -Child 'Protocol\StdFileEditing\Verb\0'); Name = ''; Value = '&Open' },
        @{ Key = (Join-FormularlyRegistryPath -Base $progIdKey -Child 'Protocol\StdFileEditing\RequestDataFormats'); Name = ''; Value = 'Formularly Equation Data,Formularly Equation,CF_METAFILEPICT,CF_ENHMETAFILE,CF_UNICODETEXT' },
        @{ Key = (Join-FormularlyRegistryPath -Base $progIdKey -Child 'Protocol\StdFileEditing\SetDataFormats'); Name = ''; Value = 'Formularly Equation Data,Formularly Equation,CF_METAFILEPICT,CF_ENHMETAFILE,CF_UNICODETEXT' },
        @{ Key = $clsidKey; Name = ''; Value = 'Formularly Equation' },
        @{ Key = (Join-FormularlyRegistryPath -Base $clsidKey -Child 'DefaultIcon'); Name = ''; Value = ($exe + ',0') },
        @{ Key = (Join-FormularlyRegistryPath -Base $clsidKey -Child 'ProgID'); Name = ''; Value = $script:FormularlyProgId },
        @{ Key = (Join-FormularlyRegistryPath -Base $clsidKey -Child 'VersionIndependentProgID'); Name = ''; Value = $script:FormularlyProgId },
        @{ Key = (Join-FormularlyRegistryPath -Base $clsidKey -Child 'LocalServer32'); Name = ''; Value = $exe },
        @{ Key = (Join-FormularlyRegistryPath -Base $clsidKey -Child 'InProcHandler32'); Name = ''; Value = 'ole32.dll' },
        @{ Key = (Join-FormularlyRegistryPath -Base $clsidKey -Child 'Verb\0'); Name = ''; Value = '&Open,0,2' },
        @{ Key = (Join-FormularlyRegistryPath -Base $clsidKey -Child 'Verb\1'); Name = ''; Value = '&Edit,0,2' },
        @{ Key = (Join-FormularlyRegistryPath -Base $clsidKey -Child 'AuxUserType\2'); Name = ''; Value = 'Equation' },
        @{ Key = (Join-FormularlyRegistryPath -Base $clsidKey -Child 'AuxUserType\3'); Name = ''; Value = 'Formularly Equation' },
        @{ Key = (Join-FormularlyRegistryPath -Base $clsidKey -Child 'MiscStatus'); Name = ''; Value = '0' }
    )
    for ($index = 0; $index -lt $formats.Count; $index++) {
        $entries += @{
            Key = (Join-FormularlyRegistryPath -Base $clsidKey -Child ([string]::Concat('DataFormats\GetSet\', $index)))
            Name = ''
            Value = $formats[$index]
        }
    }
    return $entries
}

function Get-FormularlyRegistryEntries {
    param(
        [Parameter(Mandatory = $true)][string]$ExePath,
        [ValidateSet('User', 'Machine')][string]$Scope = 'User'
    )
    $classes = Get-FormularlyClassesRoot -Scope $Scope
    $entries = @()
    $entries += @(New-FormularlyClassRegistryEntries -ClassesRoot $classes -ExePath $ExePath)
    $wow = Join-FormularlyRegistryPath -Base $classes -Child $script:FormularlyWow6432Node
    $entries += @(New-FormularlyClassRegistryEntries -ClassesRoot $wow -ExePath $ExePath)
    $exe = '"' + $ExePath + '"'
    $eqeKey = Join-FormularlyRegistryPath -Base $classes -Child '.eqe'
    $protocolKey = Join-FormularlyRegistryPath -Base $classes -Child 'formularly'
    $protocolCommand = Join-FormularlyRegistryPath -Base $protocolKey -Child 'shell\open\command'
    $entries += @(
        @{ Key = $eqeKey; Name = ''; Value = $script:FormularlyProgId; Kind = 'String' },
        @{ Key = $protocolKey; Name = ''; Value = 'URL:Formularly Protocol'; Kind = 'String' },
        @{ Key = $protocolKey; Name = 'URL Protocol'; Value = ''; Kind = 'String' },
        @{ Key = $protocolCommand; Name = ''; Value = ($exe + ' "%1"'); Kind = 'String' }
    )
    foreach ($entry in $entries) {
        if (-not $entry.ContainsKey('Kind')) { $entry['Kind'] = 'String' }
    }
    return $entries
}

function Get-FormularlyRegistryValue {
    param(
        [Parameter(Mandatory = $true)][string]$Key,
        [AllowEmptyString()][string]$Name = ''
    )
    if (-not (Test-FormularlyIsWindows)) { return $null }
    try {
        return Read-FormularlyRegistryValue -Key $Key -Name $Name
    } catch {
        return $null
    }
}

function Read-FormularlyRegistrySnapshot {
    param([Parameter(Mandatory = $true)][string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw ('Registry snapshot not found: ' + $Path)
    }
    $text = [System.IO.File]::ReadAllText($Path)
    if (-not $text.Trim()) {
        throw ('Registry snapshot is empty: ' + $Path)
    }
    $data = $text | ConvertFrom-Json
    $rawEntries = @()
    if ($null -ne $data) {
        $registryProperty = $data.PSObject.Properties['registry']
        if ($null -ne $registryProperty) {
            $rawEntries = @($registryProperty.Value)
        } else {
            $rawEntries = @($data)
        }
    }
    $snapshot = @{}
    foreach ($entry in $rawEntries) {
        if ($null -eq $entry) { continue }
        $keyProperty = $entry.PSObject.Properties['Key']
        if ($null -eq $keyProperty) { continue }
        $key = (ConvertTo-FormularlyRegistryKey -Key ([string]$keyProperty.Value)).TrimEnd('\')
        $name = ''
        $nameProperty = $entry.PSObject.Properties['Name']
        if ($null -ne $nameProperty -and $null -ne $nameProperty.Value) { $name = [string]$nameProperty.Value }
        if ($name -eq '(default)') { $name = '' }
        $value = ''
        $valueProperty = $entry.PSObject.Properties['Value']
        if ($null -ne $valueProperty -and $null -ne $valueProperty.Value) { $value = $valueProperty.Value }
        $snapshot[($key + '|' + $name)] = $value
    }
    return $snapshot
}

function Test-FormularlyRegistryRegistration {
    param(
        [Parameter(Mandatory = $true)][string]$ExePath,
        [ValidateSet('User', 'Machine')][string]$Scope = 'User',
        [string]$SnapshotPath = ''
    )
    $problems = @()
    $snapshot = $null
    if ($SnapshotPath) {
        $snapshot = Read-FormularlyRegistrySnapshot -Path $SnapshotPath
    }
    foreach ($entry in @(Get-FormularlyRegistryEntries -ExePath $ExePath -Scope $Scope)) {
        $name = [string]$entry.Name
        $displayName = $name
        if (-not $displayName) { $displayName = '(default)' }
        $key = (ConvertTo-FormularlyRegistryKey -Key ([string]$entry.Key)).TrimEnd('\')
        $value = $null
        if ($null -ne $snapshot) {
            $lookupName = $name
            if ($lookupName -eq '(default)') { $lookupName = '' }
            $lookup = $key + '|' + $lookupName
            if ($snapshot.ContainsKey($lookup)) { $value = $snapshot[$lookup] }
        } else {
            $value = Get-FormularlyRegistryValue -Key $entry.Key -Name $name
        }
        if ($null -eq $value -or [string]$value -ne [string]$entry.Value) {
            if ($problems.Count -lt 8) {
                $problems += ($entry.Key + ' [' + $displayName + ']')
            }
        }
    }
    return @{ ok = ($problems.Count -eq 0); problems = $problems }
}

function Test-FormularlyInstallDir {
    param([AllowEmptyString()][string]$Path = '')
    if (-not $Path) { return $false }
    if (-not (Test-Path -LiteralPath $Path -PathType Container)) { return $false }
    $exe = [System.IO.Path]::Combine($Path, 'formularly.exe')
    if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { return $false }
    $scriptDirs = @(
        [System.IO.Path]::Combine($Path, 'scripts', 'windows'),
        [System.IO.Path]::Combine($Path, 'scripts\windows')
    )
    foreach ($scriptDir in $scriptDirs) {
        if (Test-Path -LiteralPath $scriptDir -PathType Container) { return $true }
    }
    return $false
}

function Assert-FormularlyRemovalTarget {
    param([Parameter(Mandatory = $true)][string]$Path)
    $full = [System.IO.Path]::GetFullPath($Path)
    $trimmed = $full.TrimEnd('\', '/')
    if (-not $trimmed) {
        throw ('Refusing to remove "' + $full + '": the filesystem root is not a Formularly installation folder.')
    }
    $pathRoot = [System.IO.Path]::GetPathRoot($full)
    if ($pathRoot) {
        $rootTrimmed = $pathRoot.TrimEnd('\', '/')
        if ($trimmed -eq $rootTrimmed) {
            throw ('Refusing to remove "' + $full + '": the filesystem root is not a Formularly installation folder.')
        }
    }
    $protected = @()
    $candidates = @(
        $env:USERPROFILE,
        $env:HOME,
        $env:LOCALAPPDATA,
        $env:APPDATA,
        $env:ProgramData,
        $env:ProgramFiles,
        [Environment]::GetEnvironmentVariable('ProgramFiles(x86)'),
        [Environment]::GetFolderPath('UserProfile'),
        [Environment]::GetFolderPath('Desktop')
    )
    foreach ($candidate in $candidates) {
        if (-not $candidate) { continue }
        try {
            $protected += ([System.IO.Path]::GetFullPath($candidate).TrimEnd('\', '/'))
        } catch {
        }
    }
    foreach ($item in $protected) {
        if ($item -and $trimmed.Equals($item, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw ('Refusing to remove "' + $full + '": that shared folder is not a Formularly installation folder.')
        }
    }
    if (-not (Test-Path -LiteralPath $full)) { return $full }
    if (-not (Test-Path -LiteralPath $full -PathType Container)) {
        throw ('Refusing to remove "' + $full + '": the path is not a directory.')
    }
    $item = Get-Item -LiteralPath $full -Force
    if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
        throw ('Refusing to remove "' + $full + '": the folder is a link or junction, not a Formularly installation folder.')
    }
    $sourceMarkers = @(
        [System.IO.Path]::Combine($full, '.git'),
        [System.IO.Path]::Combine($full, 'native', 'crates', 'formularly-core', 'src', 'lib.rs')
    )
    foreach ($marker in $sourceMarkers) {
        if (Test-Path -LiteralPath $marker) {
            throw ('Refusing to remove "' + $full + '": it is a source checkout, not a Formularly installation folder.')
        }
    }
    if (-not (Test-FormularlyInstallDir -Path $full)) {
        throw ('Refusing to remove "' + $full + '": it does not look like a Formularly installation (formularly.exe and scripts\windows are missing).')
    }
    return $full
}

function Get-FormularlyRegistryRoots {
    param([ValidateSet('User', 'Machine')][string]$Scope = 'User')
    $classes = Get-FormularlyClassesRoot -Scope $Scope
    $progIdKey = Join-FormularlyRegistryPath -Base $classes -Child $script:FormularlyProgId
    $clsidKey = Join-FormularlyRegistryPath -Base $classes -Child ('CLSID\' + $script:FormularlyClsid)
    $eqeKey = Join-FormularlyRegistryPath -Base $classes -Child '.eqe'
    $protocolKey = Join-FormularlyRegistryPath -Base $classes -Child 'formularly'
    $uninstallKey = Get-FormularlyUninstallRoot -Scope $Scope
    $roots = @($progIdKey, $clsidKey)
    $wow = Join-FormularlyRegistryPath -Base $classes -Child $script:FormularlyWow6432Node
    $wowProgIdKey = Join-FormularlyRegistryPath -Base $wow -Child $script:FormularlyProgId
    $wowClsidKey = Join-FormularlyRegistryPath -Base $wow -Child ('CLSID\' + $script:FormularlyClsid)
    $roots += @($wowProgIdKey, $wowClsidKey)
    $roots += @($eqeKey, $protocolKey, $uninstallKey)
    return $roots
}

function Get-FormularlySharedRegistryKeys {
    return @(
        'HKCU:\',
        'HKCU:\Software',
        'HKCU:\Software\Classes',
        'HKCU:\Software\Classes\CLSID',
        'HKCU:\Software\Classes\WOW6432Node',
        'HKCU:\Software\Classes\WOW6432Node\CLSID',
        'HKCU:\Software\Microsoft',
        'HKCU:\Software\Microsoft\Windows',
        'HKCU:\Software\Microsoft\Windows\CurrentVersion',
        'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall',
        'HKLM:\',
        'HKLM:\Software',
        'HKLM:\Software\Classes',
        'HKLM:\Software\Classes\CLSID',
        'HKLM:\Software\Classes\WOW6432Node',
        'HKLM:\Software\Classes\WOW6432Node\CLSID',
        'HKLM:\Software\Microsoft',
        'HKLM:\Software\Microsoft\Windows',
        'HKLM:\Software\Microsoft\Windows\CurrentVersion',
        'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall'
    )
}

function ConvertTo-FormularlyRegistryKey {
    param([AllowEmptyString()][string]$Key = '')
    $text = $Key.Trim()
    if (-not $text) { return '' }
    $text = $text.Replace('/', '\')
    $prefixes = @(
        @{ Prefix = 'Registry::HKEY_CURRENT_USER'; Hive = 'HKCU:' },
        @{ Prefix = 'HKEY_CURRENT_USER'; Hive = 'HKCU:' },
        @{ Prefix = 'HKCU:'; Hive = 'HKCU:' },
        @{ Prefix = 'Registry::HKEY_LOCAL_MACHINE'; Hive = 'HKLM:' },
        @{ Prefix = 'HKEY_LOCAL_MACHINE'; Hive = 'HKLM:' },
        @{ Prefix = 'HKLM:'; Hive = 'HKLM:' }
    )
    foreach ($prefix in $prefixes) {
        if ($text.StartsWith($prefix.Prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
            $rest = $text.Substring($prefix.Prefix.Length).Trim()
            $rest = $rest.TrimStart('\').TrimEnd('\')
            if (-not $rest) { return $prefix.Hive + '\' }
            return [string]::Concat($prefix.Hive, '\', $rest)
        }
    }
    return $text
}

function Assert-FormularlyRegistryRoot {
    param([AllowEmptyString()][string]$Key = '')
    $display = $Key
    if ($null -eq $display) { $display = '' }
    if ($display.Trim().Length -eq 0) {
        throw 'Refusing to remove an empty registry key: only Formularly-owned keys may be removed.'
    }
    if ($display.Contains('*') -or $display.Contains('?') -or $display.Contains('[') -or $display.Contains(']')) {
        throw ('Refusing to remove registry key "' + $display + '": wildcard paths are not allowed.')
    }
    $canonical = ConvertTo-FormularlyRegistryKey -Key $display
    if ($canonical.Contains('..') -or $canonical.Contains('%')) {
        throw ('Refusing to remove registry key "' + $display + '": invalid registry path.')
    }
    $lower = $canonical.ToLowerInvariant()
    foreach ($shared in @(Get-FormularlySharedRegistryKeys)) {
        if ($lower -eq $shared.ToLowerInvariant()) {
            throw ('Refusing to remove shared registry parent "' + $canonical + '": only Formularly-owned keys may be removed.')
        }
    }
    $allowed = @()
    $allowed += @(Get-FormularlyRegistryRoots -Scope 'User')
    $allowed += @(Get-FormularlyRegistryRoots -Scope 'Machine')
    foreach ($entry in $allowed) {
        if ($lower -eq $entry.ToLowerInvariant()) { return $canonical }
    }
    throw ('Refusing to remove registry key "' + $canonical + '": not a Formularly-owned key.')
}

function Assert-FormularlyRegistryWriteKey {
    param(
        [AllowEmptyString()][string]$Key = '',
        [ValidateSet('User', 'Machine')][string]$Scope = 'User'
    )
    $display = $Key
    if ($null -eq $display) { $display = '' }
    if ($display.Trim().Length -eq 0) { throw 'Refusing to write an empty registry key.' }
    if ($display.Contains('*') -or $display.Contains('?') -or $display.Contains('[') -or $display.Contains(']')) {
        throw ('Refusing to write registry key "' + $display + '": wildcard paths are not allowed.')
    }
    $canonical = ConvertTo-FormularlyRegistryKey -Key $display
    if ($canonical.Contains('..') -or $canonical.Contains('%')) {
        throw ('Refusing to write registry key "' + $display + '": invalid registry path.')
    }
    $lower = $canonical.ToLowerInvariant()
    foreach ($root in @(Get-FormularlyRegistryRoots -Scope $Scope)) {
        $rootLower = $root.ToLowerInvariant()
        if ($lower -eq $rootLower) { return $canonical }
        if ($lower.StartsWith($rootLower + '\')) { return $canonical }
    }
    throw ('Refusing to write registry key "' + $canonical + '": outside the Formularly-owned keys for the ' + $Scope.ToLowerInvariant() + ' installation.')
}

function Get-FormularlyUninstallRegistryValues {
    param(
        [Parameter(Mandatory = $true)][string]$Version,
        [Parameter(Mandatory = $true)][string]$InstallDir,
        [Parameter(Mandatory = $true)][string]$ExePath,
        [Parameter(Mandatory = $true)][string]$UninstallString
    )
    return @(
        @{ Name = 'DisplayName'; Value = 'Formularly'; Kind = 'String' },
        @{ Name = 'DisplayVersion'; Value = $Version; Kind = 'String' },
        @{ Name = 'Publisher'; Value = 'Formularly'; Kind = 'String' },
        @{ Name = 'InstallLocation'; Value = $InstallDir; Kind = 'String' },
        @{ Name = 'DisplayIcon'; Value = ($ExePath + ',0'); Kind = 'String' },
        @{ Name = 'UninstallString'; Value = $UninstallString; Kind = 'String' },
        @{ Name = 'NoModify'; Value = 1; Kind = 'DWord' },
        @{ Name = 'NoRepair'; Value = 1; Kind = 'DWord' }
    )
}

function Write-FormularlyUninstallEntry {
    param(
        [Parameter(Mandatory = $true)][string]$Key,
        [Parameter(Mandatory = $true)][string]$Version,
        [Parameter(Mandatory = $true)][string]$InstallDir,
        [Parameter(Mandatory = $true)][string]$ExePath,
        [Parameter(Mandatory = $true)][string]$UninstallString
    )
    foreach ($item in @(Get-FormularlyUninstallRegistryValues -Version $Version -InstallDir $InstallDir -ExePath $ExePath -UninstallString $UninstallString)) {
        Write-FormularlyRegistryValue -Key $Key -Name $item.Name -Value $item.Value -Kind $item.Kind
    }
}

function New-FormularlyPlan {
    param(
        [Parameter(Mandatory = $true)][string]$SourceRoot,
        [Parameter(Mandatory = $true)][string]$InstallDir,
        [Parameter(Mandatory = $true)][string]$ExePath,
        [string]$DesktopExePath = '',
        [string]$ConsoleExePath = '',
        [string]$WindowExePath = '',
        [bool]$CreateShortcuts = $true,
        [bool]$DesktopShortcut = $true,
        [bool]$StartMenuShortcut = $true,
        [bool]$Associations = $true,
        [bool]$Protocol = $true,
        [bool]$MachineWide = $false
    )
    $scope = 'User'
    if ($MachineWide) { $scope = 'Machine' }
    $version = Get-FormularlyVersion -SourceRoot $SourceRoot
    $installedExe = (Join-FormularlyPath -Base $InstallDir -Child 'formularly.exe')
    $files = @()
    $files += @{ From = $ExePath; To = $installedExe; Kind = 'executable' }
    if ($DesktopExePath) {
        $files += @{ From = $DesktopExePath; To = (Join-FormularlyPath -Base $InstallDir -Child 'formularly-desktop.exe'); Kind = 'executable' }
    }
    if ($ConsoleExePath) {
        # Console-subsystem launcher: cmd.exe and PowerShell prefer .com over
        # .exe by PATHEXT, so "formularly" waits and redirects like a console
        # program while the shortcuts and COM still start the windowed exe.
        $files += @{ From = $ConsoleExePath; To = (Join-FormularlyPath -Base $InstallDir -Child 'formularly.com'); Kind = 'executable' }
    }
    if ($WindowExePath) {
        $files += @{ From = $WindowExePath; To = (Join-FormularlyPath -Base $InstallDir -Child 'formularly-window.exe'); Kind = 'executable' }
    }
    foreach ($dir in @('app', 'data', 'office', 'examples')) {
        $sourceDir = Join-Path $SourceRoot $dir
        if (-not (Test-Path -LiteralPath $sourceDir)) { throw ("Missing source folder: " + $sourceDir) }
        $files += @{ From = $sourceDir; To = (Join-FormularlyPath -Base $InstallDir -Child $dir); Kind = 'directory' }
    }
    foreach ($scriptName in @('common.ps1', 'install.ps1', 'uninstall.ps1', 'verify.ps1', 'check-ole.ps1', 'check-scripts.ps1', 'check-word.ps1', 'install.cmd', 'uninstall.cmd', 'install-machine.cmd', 'uninstall-machine.cmd', 'README.md')) {
        $scriptSource = Join-Path (Join-Path $SourceRoot 'scripts/windows') $scriptName
        if (Test-Path -LiteralPath $scriptSource) {
            $files += @{
                From = $scriptSource
                To = (Join-FormularlyPath -Base $InstallDir -Child ('scripts/windows/' + $scriptName))
                Kind = 'file'
            }
        }
    }
    foreach ($doc in @('LICENSE', 'README.md', 'THIRD_PARTY_NOTICES.md')) {
        $sourceDoc = Join-Path $SourceRoot $doc
        if (Test-Path -LiteralPath $sourceDoc) {
            $files += @{ From = $sourceDoc; To = (Join-FormularlyPath -Base $InstallDir -Child $doc); Kind = 'file' }
        }
    }
    $iconSource = Join-Path $SourceRoot 'scripts/windows/payload/formularly.ico'
    $iconTarget = (Join-FormularlyPath -Base $InstallDir -Child 'formularly.ico')
    if (Test-Path -LiteralPath $iconSource) {
        $files += @{ From = $iconSource; To = $iconTarget; Kind = 'file' }
    }
    $allRegistry = @(Get-FormularlyRegistryEntries -ExePath $installedExe -Scope $scope)
    $registry = @($allRegistry | Where-Object {
        $key = $_.Key
        $isEqe = $key.EndsWith('\.eqe')
        $isProtocol = $key.EndsWith('\formularly') -or $key.Contains('\formularly\')
        if (-not $Associations -and $isEqe) { return $false }
        if (-not $Protocol -and $isProtocol) { return $false }
        return $true
    })
    $shortcutList = @()
    if ($CreateShortcuts) {
        if ($DesktopShortcut) {
            $shortcutList += @{ Location = 'desktop'; Name = 'Formularly.lnk'; Target = $installedExe; Icon = $iconTarget }
        }
        if ($StartMenuShortcut) {
            $shortcutList += @{ Location = 'start-menu'; Name = 'Formularly.lnk'; Target = $installedExe; Icon = $iconTarget }
        }
    }
    $roots = @(Get-FormularlyRegistryRoots -Scope $scope | Where-Object {
        $key = $_
        if (-not $Associations -and $key.EndsWith('\.eqe')) { return $false }
        if (-not $Protocol -and ($key.EndsWith('\formularly') -or $key.Contains('\formularly\'))) { return $false }
        return $true
    })
    $uninstallKey = Get-FormularlyUninstallRoot -Scope $scope
    $uninstallScript = (Join-FormularlyPath -Base $InstallDir -Child 'scripts/windows/uninstall.ps1')
    $uninstallCommand = 'powershell -NoProfile -ExecutionPolicy Bypass -File "' + $uninstallScript + '"'
    if ($MachineWide) { $uninstallCommand = $uninstallCommand + ' -MachineWide' }
    return @{
        product = 'Formularly'
        version = $version
        scope = $scope.ToLowerInvariant()
        machineWide = [bool]$MachineWide
        requiresElevation = [bool]$MachineWide
        elevated = (Test-FormularlyIsElevated)
        source = $SourceRoot
        installDir = $InstallDir
        executable = $installedExe
        classesRoot = (Get-FormularlyClassesRoot -Scope $scope)
        files = $files
        registry = $registry
        registryRoots = $roots
        shortcuts = $shortcutList
        associations = $Associations
        protocol = $Protocol
        uninstallKey = $uninstallKey
        uninstallString = $uninstallCommand
        userDataDir = (Get-FormularlyUserDataDir)
        userDataFolders = @(Get-FormularlyUserDataFolders)
    }
}

function Write-FormularlyRegistryEntries {
    param(
        [Parameter(Mandatory = $true)][object[]]$Entries,
        [ValidateSet('User', 'Machine')][string]$Scope = 'User'
    )
    if (-not (Test-FormularlyIsWindows)) {
        throw 'Writing the Windows registry is only available on Windows.'
    }
    foreach ($entry in $Entries) {
        [void](Assert-FormularlyRegistryWriteKey -Key ([string]$entry.Key) -Scope $Scope)
        $kind = 'String'
        if ($entry.ContainsKey('Kind') -and $entry.Kind) { $kind = [string]$entry.Kind }
        Write-FormularlyRegistryValue -Key ([string]$entry.Key) -Name ([string]$entry.Name) -Value $entry.Value -Kind $kind
    }
}

function Remove-FormularlyRegistryRoots {
    param(
        [Parameter(Mandatory = $true)][object[]]$Roots,
        [ValidateSet('Any', 'User', 'Machine')][string]$Scope = 'Any',
        [switch]$ValidateOnly
    )
    $allowed = @()
    if ($Scope -eq 'Any' -or $Scope -eq 'User') {
        $allowed += @(Get-FormularlyRegistryRoots -Scope 'User')
    }
    if ($Scope -eq 'Any' -or $Scope -eq 'Machine') {
        $allowed += @(Get-FormularlyRegistryRoots -Scope 'Machine')
    }
    $validated = @()
    foreach ($root in $Roots) {
        $canonical = Assert-FormularlyRegistryRoot -Key ([string]$root)
        $matched = $false
        foreach ($entry in $allowed) {
            if ($canonical.ToLowerInvariant() -eq $entry.ToLowerInvariant()) { $matched = $true }
        }
        if (-not $matched) {
            throw ('Refusing to remove registry key "' + $canonical + '": not part of the ' + $Scope.ToLowerInvariant() + ' Formularly registration.')
        }
        $validated += @($canonical)
    }
    if ($ValidateOnly) { return $validated }
    if (-not (Test-FormularlyIsWindows)) {
        throw 'Removing Windows registry keys is only available on Windows.'
    }
    foreach ($root in $validated) {
        Remove-FormularlyRegistryKey -Key $root
    }
    return $validated
}

function Write-FormularlyJson {
    param([Parameter(Mandatory = $true)]$Object, [string]$Path = '')
    $json = $Object | ConvertTo-Json -Depth 8
    if ($Path) {
        $parent = [System.IO.Path]::GetDirectoryName($Path)
        if ($parent -and -not (Test-Path -LiteralPath $parent)) {
            New-Item -ItemType Directory -Path $parent -Force | Out-Null
        }
        [System.IO.File]::WriteAllText($Path, $json, (New-Object System.Text.UTF8Encoding($false)))
    }
    return $json
}
