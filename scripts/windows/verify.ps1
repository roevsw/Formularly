#requires -Version 5.1
<#
.SYNOPSIS
Checks an installed Formularly copy: executable, version, self-test and class registration.

.DESCRIPTION
Reads the installed executable's version and self-test output and, on Windows,
checks every registry value the installer writes for the selected scope. Pass
-MachineWide to check a machine-wide installation under %ProgramFiles% and
HKLM\Software\Classes instead of the per-user installation.

Pass -SkipRegistry to leave the registry unread (for example on a test machine
whose own installation must not influence the result), or -RegistrySnapshot
FILE to compare the expected values against a JSON file with the same shape as
an installation plan's registry list instead of the live registry. Both
options work on any operating system.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = '',
    [string]$Binary = '',
    [switch]$MachineWide,
    [switch]$SkipSelftest,
    [switch]$SkipRegistry,
    [string]$RegistrySnapshot = '',
    [string]$LogFile = '',
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

try {
    $scope = 'User'
    if ($MachineWide) { $scope = 'Machine' }
    $target = Resolve-FormularlyInstallDir -InstallDir $InstallDir -MachineWide:$MachineWide
    $exe = $Binary
    if (-not $exe) {
        $exe = [System.IO.Path]::Combine($target, 'formularly.exe')
    }
    if (-not (Test-Path -LiteralPath $exe)) {
        Write-Output (@{ ok = $false; error = ('executable not found: ' + $exe) } | ConvertTo-Json -Depth 4)
        exit 1
    }
    $versionRun = Invoke-FormularlyProcess -FilePath $exe -ArgumentList @('--version')
    $versionOutput = (($versionRun.StdOut + $versionRun.StdErr) -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -First 1)
    if ($null -eq $versionOutput) { $versionOutput = '' }
    $versionOutput = ([string]$versionOutput).Trim()
    $versionOk = ($versionRun.ExitCode -eq 0) -and ($versionOutput -match '^Formularly [0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$')
    $selftestOk = $true
    $selftestLine = 'skipped'
    if (-not $SkipSelftest) {
        $selfRun = Invoke-FormularlyProcess -FilePath $exe -ArgumentList @('selftest')
        $selfOutput = $selfRun.StdOut + $selfRun.StdErr
        $selftestLine = (($selfOutput -split "`r?`n") | Where-Object { $_ -match 'checks passed' } | Select-Object -First 1)
        $selftestOk = ($selfRun.ExitCode -eq 0) -and ($selfOutput -match '19/19 checks passed')
    }
    $registryOk = $true
    $registryChecked = $false
    $registrySource = 'unavailable'
    $registryProblems = @()
    if ($SkipRegistry) {
        $registrySource = 'skipped'
    } elseif ($RegistrySnapshot) {
        $registryChecked = $true
        $registrySource = 'snapshot'
        $registryCheck = Test-FormularlyRegistryRegistration -ExePath $exe -Scope $scope -SnapshotPath $RegistrySnapshot
        $registryOk = [bool]$registryCheck.ok
        $registryProblems = @($registryCheck.problems)
    } elseif (Test-FormularlyIsWindows) {
        $registryChecked = $true
        $registrySource = 'live'
        $registryCheck = Test-FormularlyRegistryRegistration -ExePath $exe -Scope $scope
        $registryOk = [bool]$registryCheck.ok
        $registryProblems = @($registryCheck.problems)
    }
    $ok = $versionOk -and $selftestOk -and $registryOk
    $result = @{
        ok = $ok
        executable = $exe
        scope = $scope.ToLowerInvariant()
        machineWide = [bool]$MachineWide
        version = $versionOutput
        versionOk = $versionOk
        selftest = $selftestLine
        selftestOk = $selftestOk
        registryChecked = $registryChecked
        registryOk = $registryOk
        registrySource = $registrySource
        registryProblems = $registryProblems
        registryRoots = @(Get-FormularlyRegistryRoots -Scope $scope)
        dryRun = [bool]$DryRun
    }
    Write-Output ($result | ConvertTo-Json -Depth 5)
    if ($ok) { exit 0 } else { exit 1 }
} catch {
    [void](Write-FormularlyFailure -ErrorRecord $_ -LogFile $LogFile)
    exit 1
}
