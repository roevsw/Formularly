#requires -Version 5.1
<#
.SYNOPSIS
Removes Formularly installed for the current user, or a machine-wide installation.

.DESCRIPTION
Deletes the installed executable and application files, removes the registered
Formularly.Equation OLE class, the .eqe file association, the formularly://
protocol, the Programs and Features entry and the shortcuts. With -DryRun the
plan is printed and nothing is changed.

Only keys that the installer itself creates are removed. Every path is checked
against the exact Formularly-owned list before anything is deleted, so shared
parents such as HKCU\Software\Classes or HKCU\Software are refused.

Before the install folder is deleted it must contain formularly.exe and a
scripts\windows folder. Any other folder, a source checkout, a link or a
shared folder is refused and left untouched; -DryRun reports whether the
folder has the installation markers.

.PARAMETER MachineWide
Remove a machine-wide installation under %ProgramFiles%\Formularly and its
HKLM\Software\Classes registration. Requires an elevated PowerShell session.

.PARAMETER KeepData
Keep Formularly's local data folders (%LOCALAPPDATA%\Formularly\ole, runtime
and certificates). Without an option, an interactive uninstall asks whether to
keep them (only an explicit no removes them) and a non-interactive uninstall
removes them.

.PARAMETER RemoveData
Remove Formularly's local data folders without asking. The alias -Purge is
accepted.

.PARAMETER Silent
Do not ask anything. The data folders are removed unless -KeepData is passed.

.PARAMETER SkipRegistry
Do not read the current user's existing registration when the plan is built.
#>
[CmdletBinding()]
param(
    [string]$InstallDir = '',
    [switch]$MachineWide,
    [switch]$DryRun,
    [switch]$KeepShortcuts,
    [switch]$KeepData,
    [Alias('Purge')][switch]$RemoveData,
    [switch]$Silent,
    [switch]$SkipRegistry,
    [string]$DataDir = '',
    [string]$LogFile = '',
    [switch]$Quiet
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

try {
    if ($KeepData -and $RemoveData) {
        throw 'Choose either -KeepData or -RemoveData, not both.'
    }
    $scope = 'User'
    if ($MachineWide) { $scope = 'Machine' }
    $target = Resolve-FormularlyInstallDir -InstallDir $InstallDir -MachineWide:$MachineWide
    $roots = @(Get-FormularlyRegistryRoots -Scope $scope)
    $shortcutNames = @()
    if (-not $KeepShortcuts) { $shortcutNames = @('Formularly.lnk') }
    $resolvedDataDir = Get-FormularlyUserDataDir -DataDir $DataDir
    $dataFolders = @(Get-FormularlyUserDataFolders)
    $dataExisting = @(Get-FormularlyUserDataExisting -DataDir $resolvedDataDir)
    $interactive = ([Environment]::UserInteractive -and -not [Console]::IsInputRedirected -and -not $Silent)
    $askData = ((-not $KeepData) -and (-not $RemoveData) -and $interactive)
    $removeDataFlag = [bool]$RemoveData
    if ((-not $KeepData) -and (-not $RemoveData) -and (-not $interactive)) { $removeDataFlag = $true }
    $plan = @{
        installDir = $target
        scope = $scope.ToLowerInvariant()
        machineWide = [bool]$MachineWide
        requiresElevation = [bool]$MachineWide
        elevated = (Test-FormularlyIsElevated)
        exists = (Test-Path -LiteralPath $target)
        isFormularlyInstallation = (Test-FormularlyInstallDir -Path $target)
        registryRoots = $roots
        shortcutNames = $shortcutNames
        dataDir = $resolvedDataDir
        dataFolders = $dataFolders
        dataExisting = $dataExisting
        removeData = $removeDataFlag
        askData = $askData
        interactive = $interactive
        silent = [bool]$Silent
        keepDataRequested = [bool]$KeepData
        removeDataRequested = [bool]$RemoveData
        legacyUser = (Get-FormularlyLegacyUserInstallation -SkipRegistry:([bool]$SkipRegistry -or -not (Test-FormularlyIsWindows)))
        dryRun = [bool]$DryRun
    }
    if ($DryRun) {
        Write-Output ($plan | ConvertTo-Json -Depth 6)
        exit 0
    }
    if (Test-Path -LiteralPath $target) {
        [void](Assert-FormularlyRemovalTarget -Path $target)
    }
    if (-not (Test-FormularlyIsWindows)) {
        throw 'uninstall.ps1 removes a Windows installation. Pass -DryRun to inspect the plan on other systems.'
    }
    if ($MachineWide -and -not (Test-FormularlyIsElevated)) {
        throw 'Removing a machine-wide installation deletes keys under HKEY_LOCAL_MACHINE and files in %ProgramFiles% and needs an elevated PowerShell window (Run as administrator).'
    }
    if (-not $Quiet) { Write-Host ('==> Removing Formularly from ' + $target + ' (' + $scope.ToLowerInvariant() + ' scope)') }
    $removedRoots = @(Remove-FormularlyRegistryRoots -Roots $roots -Scope $scope)
    if (-not $KeepShortcuts) {
        if ($MachineWide) {
            $folders = @([Environment]::GetFolderPath('CommonDesktopDirectory'), [Environment]::GetFolderPath('CommonPrograms'))
            if ($env:USERPROFILE) {
                $folders += @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))
            }
        } else {
            $folders = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))
        }
        foreach ($folder in $folders) {
            if (-not $folder) { continue }
            $path = [System.IO.Path]::Combine($folder, 'Formularly.lnk')
            if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Force }
        }
    }
    if (Test-Path -LiteralPath $target) {
        Remove-Item -LiteralPath $target -Recurse -Force
    }
    $removedData = @()
    $keptData = $false
    if ($resolvedDataDir) {
        if ($dataExisting.Count -gt 0) {
            [void](Assert-FormularlyUserDataDir -Path $resolvedDataDir)
        }
        $shouldRemove = $removeDataFlag
        if ($askData -and $dataExisting.Count -gt 0) {
            [Console]::Write('Keep Formularly local data (temporary sessions, service state and certificates)? [Y/n] ')
            $answer = [Console]::ReadLine()
            # Only an explicit no removes the data; Enter, yes, any other
            # answer and a closed input keep all three folders, as the MSI
            # uninstall action does.
            $shouldRemove = ($null -ne $answer -and $answer.Trim() -match '^(?i)n(o)?$')
        }
        if ($shouldRemove) {
            if (-not $Quiet) { Write-Host ('==> Removing Formularly local data from ' + $resolvedDataDir) }
            $removedData = @(Remove-FormularlyUserData -DataDir $resolvedDataDir)
        } else {
            $keptData = ($dataExisting.Count -gt 0)
        }
    }
    Write-Output (@{
        ok = $true
        removed = $target
        scope = $scope.ToLowerInvariant()
        machineWide = [bool]$MachineWide
        registryRoots = $removedRoots
        dataDir = $resolvedDataDir
        dataRemoved = $removedData
        dataKept = $keptData
        silent = [bool]$Silent
        legacyUser = (Get-FormularlyLegacyUserInstallation -SkipRegistry:([bool]$SkipRegistry -or -not (Test-FormularlyIsWindows)))
    } | ConvertTo-Json -Depth 6)
    exit 0
} catch {
    [void](Write-FormularlyFailure -ErrorRecord $_ -LogFile $LogFile)
    exit 1
}
