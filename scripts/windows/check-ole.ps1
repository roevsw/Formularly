#requires -Version 5.1
<#
.SYNOPSIS
Checks how the Formularly.Equation COM class is registered and whether COM can start it.

.DESCRIPTION
Reads both registry views (64-bit and 32-bit) for the per-user and machine-wide
class keys, then calls the standard COM lookup and activation functions
(CLSIDFromProgID, ProgIDFromCLSID, CoGetClassObject and CoCreateInstance with
CLSCTX_LOCAL_SERVER) and reports each HRESULT with its duration and the server
process it started. Run it from a normal (non-elevated) PowerShell window;
when that window is 64-bit the script repeats the probe in the 32-bit Windows
PowerShell so both views are exercised by real 64-bit and 32-bit processes.

The probe starts formularly.exe through COM when the class is registered. Any
process it starts is stopped again before the script returns.

.PARAMETER NoLaunch
Only read the registry views and the lookup functions; do not call
CoGetClassObject or CoCreateInstance.

.PARAMETER ValidateOnly
Check the host platform and compile the COM probe type, then print a short
JSON summary without reading the registry or starting a process.

.PARAMETER Child
Internal switch used when the script re-runs itself in 32-bit PowerShell.

.PARAMETER Json
Emit the report as JSON only (no summary lines).

.PARAMETER SelfTest
Run the process-selection checks with synthetic process lists and exit; this
does not touch COM or the registry and works on every operating system.
#>
[CmdletBinding()]
param(
    [switch]$NoLaunch,
    [switch]$Child,
    [switch]$ValidateOnly,
    [switch]$Json,
    [switch]$SelfTest
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$progId = 'Formularly.Equation'
$clsid = '{14209B92-0A1B-571E-AF61-84383679BB38}'

function Test-IsWindowsHost {
    if ($env:FORMULARLY_FORCE_NON_WINDOWS -eq '1') { return $false }
    return ([System.Environment]::OSVersion.Platform -eq [System.PlatformID]::Win32NT)
}

function Get-FormularlyProcessProperty {
    param(
        [AllowNull()]$Process,
        [string]$Name,
        $Default = $null
    )
    if ($null -eq $Process) { return $Default }
    if ($Process -is [System.Collections.IDictionary]) {
        if ($Process.Contains($Name)) {
            $value = $Process[$Name]
            if ($null -eq $value) { return $Default }
            return $value
        }
        return $Default
    }
    $property = $Process.PSObject.Properties[$Name]
    if ($null -eq $property -or $null -eq $property.Value) { return $Default }
    return $property.Value
}

function Get-FormularlyProcessId {
    param([AllowNull()]$Process)
    $value = Get-FormularlyProcessProperty -Process $Process -Name 'Id' -Default 0
    try { return [int]$value } catch { return 0 }
}

function Get-FormularlyProcessParentId {
    param([AllowNull()]$Process)
    $value = Get-FormularlyProcessProperty -Process $Process -Name 'ParentProcessId' -Default 0
    try { return [int]$value } catch { return 0 }
}

function Get-FormularlyProcessCommandLine {
    param([AllowNull()]$Process)
    return [string](Get-FormularlyProcessProperty -Process $Process -Name 'CommandLine' -Default '')
}

function Get-FormularlyExecutableFromCommandLine {
    param([AllowEmptyString()][string]$CommandLine = '')
    $text = ([string]$CommandLine).Trim()
    if (-not $text) { return '' }
    if ($text.StartsWith('"')) {
        $end = $text.IndexOf('"', 1)
        if ($end -gt 1) { return $text.Substring(1, $end - 1).Trim() }
        return $text.Trim('"').Trim()
    }
    $exeMatch = [System.Text.RegularExpressions.Regex]::Match($text, '(?i)^(.+?\.exe)(\s|$)')
    if ($exeMatch.Success) { return $exeMatch.Groups[1].Value.Trim() }
    $parts = @($text -split '\s+', 2)
    if (@($parts).Count -gt 0) { return ([string]$parts[0]).Trim() }
    return $text
}

function Get-FormularlyProcessExecutablePath {
    param([AllowNull()]$Process)
    $path = [string](Get-FormularlyProcessProperty -Process $Process -Name 'ExecutablePath' -Default '')
    if ($path) { return $path }
    $commandLine = Get-FormularlyProcessCommandLine -Process $Process
    if ($commandLine) { return Get-FormularlyExecutableFromCommandLine -CommandLine $commandLine }
    return ''
}

function Get-FormularlyProcessCreationDate {
    param([AllowNull()]$Process)
    $value = Get-FormularlyProcessProperty -Process $Process -Name 'CreationDate' -Default $null
    if ($null -eq $value) { return $null }
    try { return [datetime]$value } catch { return $null }
}

function ConvertTo-FormularlyComparablePath {
    param([AllowEmptyString()][string]$Path = '')
    $text = ([string]$Path).Trim()
    if (-not $text) { return '' }
    try { $text = [System.Environment]::ExpandEnvironmentVariables($text) } catch { }
    if ($text.StartsWith('"')) { $text = Get-FormularlyExecutableFromCommandLine -CommandLine $text }
    $text = $text.Trim().Trim('"')
    if (-not $text) { return '' }
    $text = $text.Replace('/', '\')
    $prefix = ''
    if ($text.StartsWith('\\')) {
        $prefix = '\\'
        $text = $text.Substring(2)
    }
    while ($text.Contains('\\')) { $text = $text.Replace('\\', '\') }
    $text = $prefix + $text
    if ($text.Length -gt 1) { $text = $text.TrimEnd('\') }
    return $text
}

function Test-FormularlyPathEqual {
    param([AllowEmptyString()][string]$Left = '', [AllowEmptyString()][string]$Right = '')
    $first = ConvertTo-FormularlyComparablePath -Path $Left
    $second = ConvertTo-FormularlyComparablePath -Path $Right
    if (-not $first -or -not $second) { return $false }
    return [string]::Equals($first, $second, [System.StringComparison]::OrdinalIgnoreCase)
}

function Get-FormularlyProcessParentName {
    param([AllowNull()]$Process)
    $name = [string](Get-FormularlyProcessProperty -Process $Process -Name 'ParentName' -Default '')
    if (-not $name) {
        $parentPath = [string](Get-FormularlyProcessProperty -Process $Process -Name 'ParentExecutablePath' -Default '')
        if ($parentPath) {
            $normalized = $parentPath.Replace('/', '\')
            $slash = $normalized.LastIndexOf('\')
            if ($slash -ge 0) { $normalized = $normalized.Substring($slash + 1) }
            $name = $normalized
        }
    }
    $name = $name.Trim()
    if ($name.EndsWith('.exe', [System.StringComparison]::OrdinalIgnoreCase)) {
        $name = $name.Substring(0, $name.Length - 4)
    }
    return $name.ToLowerInvariant()
}

function Test-FormularlyProbeParent {
    param([AllowNull()]$Process, [int]$ProbeProcessId = 0)
    if ($ProbeProcessId -le 0) { return $false }
    return ((Get-FormularlyProcessParentId -Process $Process) -eq $ProbeProcessId)
}

function Test-FormularlyForeignParent {
    param([AllowNull()]$Process, [int]$ProbeProcessId = 0)
    $parentId = Get-FormularlyProcessParentId -Process $Process
    if ($ProbeProcessId -gt 0 -and $parentId -eq $ProbeProcessId) { return $false }
    $parentName = Get-FormularlyProcessParentName -Process $Process
    if (-not $parentName) { return $false }
    $comLaunchers = @('svchost', 'rpcss', 'dllhost', 'services', 'system')
    return (-not (@($comLaunchers) -contains $parentName))
}

function Test-FormularlyServerExecutable {
    param([AllowNull()]$Process, [string[]]$ServerPaths = @())
    $executable = Get-FormularlyProcessExecutablePath -Process $Process
    if (-not $executable) { return $false }
    foreach ($serverPath in @($ServerPaths)) {
        if (-not $serverPath) { continue }
        if (Test-FormularlyPathEqual -Left $executable -Right ([string]$serverPath)) { return $true }
    }
    return $false
}

function Get-FormularlyProcessStamp {
    param([AllowNull()]$Process)
    if ($null -eq $Process) { return '' }
    $created = ''
    $value = Get-FormularlyProcessProperty -Process $Process -Name 'CreationDate' -Default $null
    if ($null -ne $value) {
        try { $created = ([datetime]$value).ToUniversalTime().Ticks.ToString() } catch { $created = '' }
    }
    return ([string](Get-FormularlyProcessId -Process $Process) + '|' + $created)
}

function Test-FormularlyProbeCommandLine {
    param([AllowEmptyString()][string]$CommandLine = '')
    if (-not $CommandLine) { return $false }
    # COM starts LocalServer32 as "<exe> -Embedding" (the OLE server also
    # accepts /Embedding and the named aliases). Other Formularly processes
    # (serve, export, selftest, a window) were not started by this probe.
    return ($CommandLine -match '(?i)(^|\s)[-/](embedding|ole-server|oleserver|ole_server)(\s|$)')
}

function Get-FormularlyProbeProcessMatch {
    param(
        [AllowNull()]$Process,
        [string[]]$ServerPaths = @(),
        [int]$ProbeProcessId = 0
    )
    $commandLine = Get-FormularlyProcessCommandLine -Process $Process
    if (-not [string]::IsNullOrWhiteSpace($commandLine)) {
        if (Test-FormularlyProbeCommandLine -CommandLine $commandLine) { return 'command-line' }
        return ''
    }
    if (Test-FormularlyServerExecutable -Process $Process -ServerPaths $ServerPaths) {
        if (-not (Test-FormularlyForeignParent -Process $Process -ProbeProcessId $ProbeProcessId)) { return 'executable-path' }
    }
    if (Test-FormularlyProbeParent -Process $Process -ProbeProcessId $ProbeProcessId) { return 'parent-process' }
    return ''
}

function Select-FormularlyProbeProcesses {
    param(
        [object[]]$Before = @(),
        [object[]]$After = @(),
        [datetime]$ProbeStarted = [datetime]::MinValue,
        [string[]]$ServerPaths = @(),
        [int]$ProbeProcessId = 0
    )
    $beforeStamps = @{}
    foreach ($item in @($Before)) {
        if ($null -eq $item) { continue }
        $beforeStamps[(Get-FormularlyProcessStamp -Process $item)] = $true
    }
    $selectedStamps = @{}
    $started = @()
    foreach ($item in @($After)) {
        if ($null -eq $item) { continue }
        $stamp = Get-FormularlyProcessStamp -Process $item
        if ($beforeStamps.ContainsKey($stamp)) { continue }
        if ($selectedStamps.ContainsKey($stamp)) { continue }
        $match = Get-FormularlyProbeProcessMatch -Process $item -ServerPaths $ServerPaths -ProbeProcessId $ProbeProcessId
        if (-not $match) { continue }
        $created = Get-FormularlyProcessCreationDate -Process $item
        if ($null -ne $created -and $ProbeStarted -gt [datetime]::MinValue) {
            try {
                if ($created.ToUniversalTime() -lt $ProbeStarted.ToUniversalTime().AddSeconds(-2)) { continue }
            } catch {
            }
        }
        $selectedStamps[$stamp] = $true
        $started += $item
    }
    return $started
}

function Get-FormularlyServerPathsFromRegistry {
    param($Registry)
    $paths = @()
    if ($null -eq $Registry) { return $paths }
    foreach ($name in @('hkcu64', 'hkcu32', 'hklm64', 'hklm32')) {
        $view = $Registry[$name]
        if ($null -eq $view) { continue }
        $exists = [bool](Get-FormularlyProcessProperty -Process $view -Name 'exists' -Default $false)
        if (-not $exists) { continue }
        $localServer = [string](Get-FormularlyProcessProperty -Process $view -Name 'localServer32' -Default '')
        if (-not $localServer) { continue }
        $executable = Get-FormularlyExecutableFromCommandLine -CommandLine $localServer
        if ($executable) { $paths += $executable }
    }
    return @($paths | Sort-Object -Unique)
}

function New-FormularlyStartedProcessEntry {
    param(
        [AllowNull()]$Process,
        [string[]]$ServerPaths = @(),
        [int]$ProbeProcessId = 0
    )
    $created = Get-FormularlyProcessCreationDate -Process $Process
    $createdText = ''
    if ($null -ne $created) {
        try { $createdText = $created.ToUniversalTime().ToString('o') } catch { $createdText = '' }
    }
    return [pscustomobject]@{
        Id = [int](Get-FormularlyProcessId -Process $Process)
        CommandLine = Get-FormularlyProcessCommandLine -Process $Process
        ExecutablePath = Get-FormularlyProcessExecutablePath -Process $Process
        ParentProcessId = [int](Get-FormularlyProcessParentId -Process $Process)
        ParentName = [string](Get-FormularlyProcessProperty -Process $Process -Name 'ParentName' -Default '')
        CreationDate = $createdText
        IdentifiedBy = Get-FormularlyProbeProcessMatch -Process $Process -ServerPaths $ServerPaths -ProbeProcessId $ProbeProcessId
    }
}

if ($SelfTest) {
    $now = Get-Date
    $old = $now.AddMinutes(-10)
    $fresh = $now.AddSeconds(1)
    $registered = 'C:\Program Files\Formularly\formularly.exe'
    $registryViews = [ordered]@{
        hkcu64 = @{ exists = $true; localServer32 = ('"' + $registered + '"') }
        hkcu32 = @{ exists = $true; localServer32 = $registered }
        hklm64 = @{ exists = $false; localServer32 = '"D:\ignored\formularly.exe"' }
        hklm32 = @{ exists = $true; localServer32 = '' }
    }
    $serverPaths = @(Get-FormularlyServerPathsFromRegistry -Registry $registryViews)
    $probeProcessId = 900
    $before = @(
        [pscustomobject]@{ Id = 100; CommandLine = '"C:\Program Files\Formularly\formularly.exe" serve --port 1'; ExecutablePath = $registered; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $old },
        [pscustomobject]@{ Id = 600; CommandLine = '"C:\Program Files\Formularly\formularly.exe" -Embedding'; ExecutablePath = $registered; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $old },
        [pscustomobject]@{ Id = 800; CommandLine = '"C:\Program Files\Formularly\formularly.exe" serve --port 2'; ExecutablePath = $registered; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $old }
    )
    $after = @(
        [pscustomobject]@{ Id = 100; CommandLine = '"C:\Program Files\Formularly\formularly.exe" serve --port 1'; ExecutablePath = $registered; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $old },
        [pscustomobject]@{ Id = 200; CommandLine = 'D:\test\formularly.exe serve --state-dir D:\test\state'; ExecutablePath = 'D:\test\formularly.exe'; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $fresh },
        [pscustomobject]@{ Id = 300; CommandLine = '"C:\Program Files\Formularly\formularly.exe" -Embedding'; ExecutablePath = $registered; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $fresh },
        [pscustomobject]@{ Id = 400; CommandLine = '"C:\Program Files\Formularly\formularly.exe" /Embedding'; ExecutablePath = $registered; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $fresh },
        [pscustomobject]@{ Id = 500; CommandLine = '"C:\Program Files\Formularly\formularly.exe" export --format docx'; ExecutablePath = $registered; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $fresh },
        [pscustomobject]@{ Id = 600; CommandLine = '"C:\Program Files\Formularly\formularly.exe" -Embedding'; ExecutablePath = $registered; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $old },
        [pscustomobject]@{ Id = 700; CommandLine = '"C:\Program Files\Formularly\formularly.exe" -Embedding'; ExecutablePath = $registered; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $old },
        [pscustomobject]@{ Id = 800; CommandLine = '"C:\Program Files\Formularly\formularly.exe" -Embedding'; ExecutablePath = $registered; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $fresh }
    )
    $selected = @(Select-FormularlyProbeProcesses -Before $before -After $after -ProbeStarted $now -ServerPaths $serverPaths -ProbeProcessId $probeProcessId)
    $ids = @($selected | ForEach-Object { [int]$_.Id } | Sort-Object)
    $expected = @(300, 400, 800)
    $ok = (@($ids).Count -eq @($expected).Count)
    for ($index = 0; $index -lt @($expected).Count; $index++) {
        if (@($ids)[$index] -ne @($expected)[$index]) { $ok = $false }
    }
    $emptyBefore = @(
        [pscustomobject]@{ Id = 850; CommandLine = ''; ExecutablePath = $registered; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $old }
    )
    $emptyAfter = @(
        [pscustomobject]@{ Id = 810; CommandLine = ''; ExecutablePath = $registered; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $fresh },
        [pscustomobject]@{ Id = 820; CommandLine = ''; ExecutablePath = ''; ParentProcessId = $probeProcessId; ParentName = 'powershell'; CreationDate = $fresh },
        [pscustomobject]@{ Id = 830; CommandLine = ''; ExecutablePath = 'D:\test\formularly.exe'; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $fresh },
        [pscustomobject]@{ Id = 840; CommandLine = ''; ExecutablePath = $registered; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $old },
        [pscustomobject]@{ Id = 850; CommandLine = ''; ExecutablePath = $registered; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $old },
        [pscustomobject]@{ Id = 860; CommandLine = ''; ExecutablePath = 'c:\program files\formularly\FORMULARLY.EXE'; ParentProcessId = 4; ParentName = 'svchost'; CreationDate = $fresh },
        [pscustomobject]@{ Id = 870; CommandLine = ''; ExecutablePath = $registered; ParentProcessId = 500; ParentName = 'explorer'; CreationDate = $fresh }
    )
    $emptySelected = @(Select-FormularlyProbeProcesses -Before $emptyBefore -After $emptyAfter -ProbeStarted $now -ServerPaths $serverPaths -ProbeProcessId $probeProcessId)
    $emptyIds = @($emptySelected | ForEach-Object { [int]$_.Id } | Sort-Object)
    $emptyExpected = @(810, 820, 860)
    $emptyOk = (@($emptyIds).Count -eq @($emptyExpected).Count)
    for ($index = 0; $index -lt @($emptyExpected).Count; $index++) {
        if (@($emptyIds)[$index] -ne @($emptyExpected)[$index]) { $emptyOk = $false }
    }
    if (-not $emptyOk) { $ok = $false }
    $pathsOk = (@($serverPaths).Count -eq 1 -and (Test-FormularlyPathEqual -Left ([string]$serverPaths[0]) -Right $registered))
    if (-not $pathsOk) { $ok = $false }
    $matches = @()
    foreach ($item in @($emptySelected | Sort-Object Id)) {
        $matches += [pscustomobject]@{
            Id = [int](Get-FormularlyProcessId -Process $item)
            IdentifiedBy = Get-FormularlyProbeProcessMatch -Process $item -ServerPaths $serverPaths -ProbeProcessId $probeProcessId
            ExecutablePath = Get-FormularlyProcessExecutablePath -Process $item
        }
    }
    [pscustomobject]@{
        ok = $ok
        selected = $ids
        expected = $expected
        emptyCommandLine = [pscustomobject]@{
            ok = $emptyOk
            selected = $emptyIds
            expected = $emptyExpected
            matches = $matches
        }
        serverPaths = $serverPaths
        serverPathsOk = $pathsOk
        cases = @(
            'pre-existing process ignored',
            'pre-existing Embedding process ignored',
            'unrelated new serve process ignored',
            'new -Embedding selected',
            'new /Embedding selected',
            'new non-Embedding process ignored',
            'old process started before the probe ignored',
            'PID reuse with a fresh Embedding process selected',
            'empty command line with registered executable path selected',
            'empty command line matched by parent process selected',
            'empty command line with unrelated executable path ignored',
            'old empty command line process ignored',
            'pre-existing empty command line process ignored',
            'registered executable path matched without case sensitivity',
            'empty command line with unrelated parent ignored',
            'LocalServer32 executable paths read from quoted and unquoted registry values'
        )
    } | ConvertTo-Json -Depth 6
    if ($ok) { exit 0 }
    exit 1
}

if (-not (Test-IsWindowsHost)) {
    throw 'check-ole.ps1 probes the Windows COM registration and runs on Windows only.'
}

if (-not ('FormularlyComProbe' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;

public static class FormularlyComProbe
{
    [DllImport("ole32.dll")]
    private static extern int CoInitializeEx(IntPtr reserved, uint coInit);

    [DllImport("ole32.dll")]
    private static extern void CoUninitialize();

    [DllImport("ole32.dll", CharSet = CharSet.Unicode)]
    private static extern int CLSIDFromProgID(string progId, out Guid clsid);

    [DllImport("ole32.dll", CharSet = CharSet.Unicode)]
    private static extern int ProgIDFromCLSID(ref Guid clsid, out IntPtr progId);

    [DllImport("ole32.dll")]
    private static extern int CoGetClassObject(ref Guid clsid, uint context, IntPtr reserved, ref Guid iid, out IntPtr factory);

    [DllImport("ole32.dll")]
    private static extern int CoCreateInstance(ref Guid clsid, IntPtr outer, uint context, ref Guid iid, out IntPtr instance);

    public static string ClsidFromProgId(string progId)
    {
        Guid clsid;
        int hr = CLSIDFromProgID(progId, out clsid);
        if (hr != 0) { return "0x" + hr.ToString("X8"); }
        return clsid.ToString("B").ToUpperInvariant();
    }

    public static string ProgIdFromClsid(string text)
    {
        Guid clsid = new Guid(text);
        IntPtr buffer;
        int hr = ProgIDFromCLSID(ref clsid, out buffer);
        if (hr != 0) { return "0x" + hr.ToString("X8"); }
        string value = Marshal.PtrToStringUni(buffer);
        Marshal.FreeCoTaskMem(buffer);
        return value ?? "";
    }

    public static string GetClassObject(string text, bool createInstance)
    {
        Guid clsid = new Guid(text);
        Guid iid = createInstance
            ? new Guid("00000000-0000-0000-C000-000000000046")
            : new Guid("00000001-0000-0000-C000-000000000046");
        int init = CoInitializeEx(IntPtr.Zero, 2);
        Stopwatch watch = Stopwatch.StartNew();
        IntPtr pointer;
        int hr;
        try
        {
            if (createInstance)
            {
                hr = CoCreateInstance(ref clsid, IntPtr.Zero, 4, ref iid, out pointer);
            }
            else
            {
                hr = CoGetClassObject(ref clsid, 4, IntPtr.Zero, ref iid, out pointer);
            }
        }
        finally
        {
            watch.Stop();
        }
        if (hr == 0 && pointer != IntPtr.Zero)
        {
            Marshal.Release(pointer);
        }
        if (init == 0) { CoUninitialize(); }
        string name = createInstance ? "CoCreateInstance" : "CoGetClassObject";
        return name + " " + hr.ToString("X8") + " " + watch.ElapsedMilliseconds.ToString();
    }
}
'@
}

if ($ValidateOnly) {
    [pscustomobject]@{
        ok = $true
        windows = $true
        probed = $false
        is64BitProcess = [System.Environment]::Is64BitProcess
        is64BitOperatingSystem = [System.Environment]::Is64BitOperatingSystem
        progId = $progId
        clsid = $clsid
    } | ConvertTo-Json -Depth 4
    exit 0
}

function Get-FormularlyIntegrityLevel {
    try {
        $lines = @(& whoami.exe /groups 2>$null)
        foreach ($line in $lines) {
            if ([string]$line -match 'S-1-16-(\d+)') {
                $rid = [int]$Matches[1]
                $name = switch ($rid) {
                    4096 { 'Low' }
                    8448 { 'Medium Plus' }
                    8192 { 'Medium' }
                    12288 { 'High' }
                    16384 { 'System' }
                    default { 'Other' }
                }
                return @{ name = $name; sid = ('S-1-16-' + $rid) }
            }
        }
    } catch {
    }
    return @{ name = 'unknown'; sid = '' }
}

function Get-FormularlyParentProcessName {
    param([int]$ParentProcessId = 0)
    if ($ParentProcessId -le 0) { return '' }
    try {
        $parent = Get-Process -Id $ParentProcessId -ErrorAction Stop
        return [string]$parent.ProcessName
    } catch {
        return ''
    }
}

function Get-FormularlyProcesses {
    $list = @()
    try {
        foreach ($row in @(Get-CimInstance Win32_Process -Filter "Name='formularly.exe'" -ErrorAction Stop)) {
            $commandLine = ''
            if ($null -ne $row.PSObject.Properties['CommandLine'] -and $null -ne $row.CommandLine) { $commandLine = [string]$row.CommandLine }
            $executablePath = ''
            if ($null -ne $row.PSObject.Properties['ExecutablePath'] -and $null -ne $row.ExecutablePath) { $executablePath = [string]$row.ExecutablePath }
            $parentId = 0
            if ($null -ne $row.PSObject.Properties['ParentProcessId'] -and $null -ne $row.ParentProcessId) { $parentId = [int]$row.ParentProcessId }
            $list += [pscustomobject]@{
                Id = [int]$row.ProcessId
                CommandLine = $commandLine
                ExecutablePath = $executablePath
                ParentProcessId = $parentId
                ParentName = (Get-FormularlyParentProcessName -ParentProcessId $parentId)
                CreationDate = $row.CreationDate
            }
        }
        return $list
    } catch {
    }
    foreach ($process in @(Get-Process -Name 'formularly' -ErrorAction SilentlyContinue)) {
        $commandLine = ''
        $executablePath = ''
        $parentId = 0
        $created = $null
        try { $created = $process.StartTime } catch { }
        try { $executablePath = [string]$process.Path } catch { }
        try {
            $row = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $process.Id) -ErrorAction Stop
            if ($null -ne $row) {
                if ($null -ne $row.PSObject.Properties['CommandLine'] -and $null -ne $row.CommandLine) { $commandLine = [string]$row.CommandLine }
                if ($null -ne $row.PSObject.Properties['ExecutablePath'] -and $null -ne $row.ExecutablePath) { $executablePath = [string]$row.ExecutablePath }
                if ($null -ne $row.PSObject.Properties['ParentProcessId'] -and $null -ne $row.ParentProcessId) { $parentId = [int]$row.ParentProcessId }
            }
        } catch {
        }
        $list += [pscustomobject]@{
            Id = [int]$process.Id
            CommandLine = $commandLine
            ExecutablePath = $executablePath
            ParentProcessId = $parentId
            ParentName = (Get-FormularlyParentProcessName -ParentProcessId $parentId)
            CreationDate = $created
        }
    }
    return $list
}

function Read-FormularlyRegistryView {
    param([ValidateSet('CurrentUser', 'LocalMachine')][string]$Hive, [ValidateSet('Registry64', 'Registry32')][string]$View)
    $viewCode = $null
    if ($View -eq 'Registry64') {
        $viewCode = [Microsoft.Win32.RegistryView]::Registry64
    } else {
        $viewCode = [Microsoft.Win32.RegistryView]::Registry32
    }
    $root = $null
    $key = $null
    try {
        $hiveCode = [Microsoft.Win32.RegistryHive]::LocalMachine
        if ($Hive -eq 'CurrentUser') { $hiveCode = [Microsoft.Win32.RegistryHive]::CurrentUser }
        $root = [Microsoft.Win32.RegistryKey]::OpenBaseKey($hiveCode, $viewCode)
        $key = $root.OpenSubKey('Software\Classes\CLSID\' + $clsid, $false)
        if ($null -eq $key) {
            return @{ exists = $false; localServer32 = ''; progId = '' }
        }
        $local = $key.OpenSubKey('LocalServer32', $false)
        $localValue = ''
        if ($null -ne $local) {
            $localValue = [string]$local.GetValue('', '')
            $local.Dispose()
        }
        $prog = $key.OpenSubKey('ProgID', $false)
        $progValue = ''
        if ($null -ne $prog) {
            $progValue = [string]$prog.GetValue('', '')
            $prog.Dispose()
        }
        return @{ exists = $true; localServer32 = $localValue; progId = $progValue }
    } catch {
        return @{ exists = $false; localServer32 = ''; progId = ''; error = $_.Exception.Message }
    } finally {
        if ($null -ne $key) { $key.Dispose() }
        if ($null -ne $root) { $root.Dispose() }
    }
}

function Invoke-FormularlyComProbe {
    $probeStarted = Get-Date
    $before = @(Get-FormularlyProcesses)
    $integrity = Get-FormularlyIntegrityLevel
    $report = [ordered]@{
        process = 'powershell'
        is64BitProcess = [System.Environment]::Is64BitProcess
        is64BitOperatingSystem = [System.Environment]::Is64BitOperatingSystem
        integrityLevel = $integrity.name
        integritySid = $integrity.sid
        progId = $progId
        clsid = $clsid
        registry = [ordered]@{
            hkcu64 = Read-FormularlyRegistryView -Hive CurrentUser -View Registry64
            hkcu32 = Read-FormularlyRegistryView -Hive CurrentUser -View Registry32
            hklm64 = Read-FormularlyRegistryView -Hive LocalMachine -View Registry64
            hklm32 = Read-FormularlyRegistryView -Hive LocalMachine -View Registry32
        }
        clsidFromProgId = [FormularlyComProbe]::ClsidFromProgId($progId)
        progIdFromClsid = [FormularlyComProbe]::ProgIdFromClsid($clsid)
        getClassObject = ''
        createInstance = ''
        started = @()
    }
    if (-not $NoLaunch) {
        $serverPaths = @(Get-FormularlyServerPathsFromRegistry -Registry $report.registry)
        $report.getClassObject = [FormularlyComProbe]::GetClassObject($clsid, $false)
        $observed = @(Get-FormularlyProcesses)
        Start-Sleep -Milliseconds 200
        $report.createInstance = [FormularlyComProbe]::GetClassObject($clsid, $true)
        for ($sample = 0; $sample -lt 6; $sample++) {
            $observed += @(Get-FormularlyProcesses)
            Start-Sleep -Milliseconds 150
        }
        $started = @(Select-FormularlyProbeProcesses -Before $before -After $observed -ProbeStarted $probeStarted -ServerPaths $serverPaths -ProbeProcessId $PID)
        foreach ($process in $started) {
            $report.started += @(New-FormularlyStartedProcessEntry -Process $process -ServerPaths $serverPaths -ProbeProcessId $PID)
            try { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue } catch { }
        }
    }
    return $report
}

$main = Invoke-FormularlyComProbe | ConvertTo-Json -Depth 8 | ConvertFrom-Json
$reports = @($main)

if (-not $Child -and [System.Environment]::Is64BitOperatingSystem -and [System.Environment]::Is64BitProcess) {
    $syswow = [System.IO.Path]::Combine($env:SystemRoot, 'SysWOW64', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
    if (Test-Path -LiteralPath $syswow) {
        $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath, '-Child', '-Json')
        if ($NoLaunch) { $arguments += '-NoLaunch' }
        $previousPreference = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            $output = & $syswow @arguments 2>&1
            $text = @($output | ForEach-Object { [string]$_ }) -join "`n"
            $start = $text.IndexOf('{')
            if ($start -ge 0) {
                $childReport = $text.Substring($start) | ConvertFrom-Json
                $reports += $childReport
            }
        } catch {
            $reports += [pscustomobject]@{ process = 'powershell-32'; error = $_.Exception.Message }
        } finally {
            $ErrorActionPreference = $previousPreference
        }
    }
}

if ($Json) {
    if ($reports.Count -eq 1) { $reports[0] | ConvertTo-Json -Depth 8 } else { $reports | ConvertTo-Json -Depth 8 }
    exit 0
}

foreach ($report in $reports) {
    $bits = if ($report.is64BitProcess) { '64-bit' } else { '32-bit' }
    Write-Output ("Process: " + $bits + " PowerShell on " + [System.Environment]::OSVersion.VersionString + ", integrity " + $report.integrityLevel + " (" + $report.integritySid + ")")
    if ($report.PSObject.Properties['error']) {
        Write-Output ("  error: " + $report.error)
        continue
    }
    foreach ($name in @('hkcu64', 'hkcu32', 'hklm64', 'hklm32')) {
        $view = $report.registry.$name
        if ($view.exists) {
            Write-Output ("  " + $name + ": found, LocalServer32 = " + $view.localServer32 + ", ProgID = " + $view.progId)
        } else {
            Write-Output ("  " + $name + ": no CLSID key")
        }
    }
    Write-Output ("  CLSIDFromProgID:  " + $report.clsidFromProgId)
    Write-Output ("  ProgIDFromCLSID:  " + $report.progIdFromClsid)
    if ($report.getClassObject) { Write-Output ("  " + $report.getClassObject) }
    if ($report.createInstance) { Write-Output ("  " + $report.createInstance) }
    if (@($report.started).Count -gt 0) {
        foreach ($process in @($report.started)) {
            $commandLine = [string]$process.CommandLine
            $executablePath = [string]$process.ExecutablePath
            if (-not $executablePath) { $executablePath = Get-FormularlyExecutableFromCommandLine -CommandLine $commandLine }
            if (-not [string]::IsNullOrWhiteSpace($commandLine)) {
                Write-Output ("  started and stopped: pid " + $process.Id + " " + $commandLine)
            } else {
                $detail = $executablePath
                if (-not $detail) { $detail = '(executable path not available)' }
                $notes = @()
                if ($process.IdentifiedBy -eq 'parent-process') { $notes += 'identified by parent process' }
                elseif ($process.IdentifiedBy -eq 'executable-path') { $notes += 'identified by registered LocalServer32 executable' }
                if ($process.ParentProcessId) { $notes += ('parent pid ' + $process.ParentProcessId) }
                if ($process.CreationDate) { $notes += ('created ' + $process.CreationDate) }
                if (@($notes).Count -gt 0) { $detail += ' (' + (@($notes) -join '; ') + ')' }
                Write-Output ("  started and stopped: pid " + $process.Id + " " + $detail + " (command line not available)")
            }
        }
    } else {
        $launched = if ($report.getClassObject) { ' (no new formularly server process seen)' } else { '' }
        if ($launched) { Write-Output ("  " + $launched.Trim()) }
    }
}
