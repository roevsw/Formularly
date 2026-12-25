#requires -Version 5.1
<#
.SYNOPSIS
Installs Formularly for the current user, or machine-wide from an elevated PowerShell window.

.DESCRIPTION
Copies the native application (formularly.exe, formularly-desktop.exe, app/,
data/, office/, examples/ and the installer scripts) into the install folder,
creates Start menu and desktop shortcuts, registers the .eqe file association,
the formularly:// URL protocol and the Formularly.Equation OLE class with COM
subkeys whose default values hold the data, and adds an entry under Programs
and Features.

The default install is per-user: files go to %LOCALAPPDATA%\Programs\Formularly
and the registry entries go to HKCU\Software\Classes, so no administrator
rights are needed. The COM class and ProgID are written to both registry views
(the native view and its WOW6432Node view), with default values stored as
the COM subkeys expect. Pass -MachineWide from an elevated PowerShell window to install for
all users under %ProgramFiles%\Formularly with the class and ProgID under
HKLM\Software\Classes and its WOW6432Node view. Elevated programs and
administrator sessions with User Account Control turned off use only the
per-machine store, so -MachineWide is the option for those accounts.

Python and pip environments are not used: the installed application is the
native executable.

.PARAMETER SourceDir
Formularly checkout containing app/, data/, office/, examples/ and native/.

.PARAMETER InstallDir
Destination folder. Defaults to %LOCALAPPDATA%\Programs\Formularly, or
%ProgramFiles%\Formularly with -MachineWide.

.PARAMETER Binary
Path to formularly.exe. Defaults to target\release, native\target\release or
dist\windows-x64 under the checkout.

.PARAMETER MachineWide
Install for every account under %ProgramFiles%\Formularly and register the
class and ProgID in HKLM\Software\Classes. Requires an elevated session.

.PARAMETER CleanLegacyUser
When a machine-wide installation detects the legacy per-user program folder
under %LOCALAPPDATA%\Programs\Formularly, remove that folder too. Without the
switch the folder is left in place and reported in the result.

.PARAMETER SkipRegistry
Do not read the current user's existing registration when the plan is built.

.PARAMETER DryRun
Print the complete installation plan (files, registry values, shortcuts)
without creating folders, copying files, changing the registry or starting a
process. Pass -PlanFile or -DryRunRoot to save the plan as JSON.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File install.ps1

.EXAMPLE
powershell -ExecutionPolicy Bypass -File install.ps1 -DryRun -PlanFile plan.json

.EXAMPLE
powershell -ExecutionPolicy Bypass -File install.ps1 -MachineWide
#>
[CmdletBinding()]
param(
    [string]$SourceDir = '',
    [string]$InstallDir = '',
    [string]$Binary = '',
    [string]$DesktopBinary = '',
    [string]$ConsoleBinary = '',
    [string]$WindowBinary = '',
    [switch]$MachineWide,
    [switch]$NoShortcuts,
    [switch]$NoDesktopShortcut,
    [switch]$NoStartMenuShortcut,
    [switch]$NoAssociations,
    [switch]$NoProtocol,
    [switch]$NoUninstallEntry,
    [switch]$NoLaunch,
    [switch]$SkipVerify,
    [switch]$SkipSelftest,
    [switch]$CleanLegacyUser,
    [switch]$SkipRegistry,
    [switch]$DryRun,
    [string]$DryRunRoot = '',
    [string]$PlanFile = '',
    [string]$LogFile = '',
    [switch]$Quiet
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

function Write-Stage {
    param([string]$Message)
    if (-not $Quiet) { Write-Host ('==> ' + $Message) }
}

try {
    $source = Get-FormularlySourceRoot -Start $SourceDir
    $version = Get-FormularlyVersion -SourceRoot $source
    $exe = Find-FormularlyExecutable -SourceRoot $source -Binary $Binary -Name 'formularly.exe'
    if (-not $exe) {
        throw 'formularly.exe was not found. Build it with "cargo build --release -p formularly-cli" or pass -Binary.'
    }
    $desktopExe = ''
    if (-not $DesktopBinary) {
        $desktopExe = Find-FormularlyExecutable -SourceRoot $source -Name 'formularly-desktop.exe'
    } else {
        $desktopExe = Find-FormularlyExecutable -SourceRoot $source -Binary $DesktopBinary -Name 'formularly-desktop.exe'
    }
    $consoleExe = ''
    if (-not $ConsoleBinary) {
        $consoleExe = Find-FormularlyExecutable -SourceRoot $source -Name 'formularly-console.exe'
    } else {
        $consoleExe = Find-FormularlyExecutable -SourceRoot $source -Binary $ConsoleBinary -Name 'formularly-console.exe'
    }
    $windowExe = ''
    if (-not $WindowBinary) {
        $windowExe = Find-FormularlyExecutable -SourceRoot $source -Name 'formularly-window.exe'
    } else {
        $windowExe = Find-FormularlyExecutable -SourceRoot $source -Binary $WindowBinary -Name 'formularly-window.exe'
    }
    $target = Resolve-FormularlyInstallDir -InstallDir $InstallDir -MachineWide:$MachineWide
    $scope = 'User'
    if ($MachineWide) { $scope = 'Machine' }
    $shortcuts = -not $NoShortcuts
    $plan = New-FormularlyPlan -SourceRoot $source -InstallDir $target -ExePath $exe -DesktopExePath $desktopExe -ConsoleExePath $consoleExe -WindowExePath $windowExe `
        -CreateShortcuts $shortcuts -DesktopShortcut (-not $NoDesktopShortcut) -StartMenuShortcut (-not $NoStartMenuShortcut) `
        -Associations (-not $NoAssociations) -Protocol (-not $NoProtocol) -MachineWide ([bool]$MachineWide)
    $plan['dryRun'] = [bool]$DryRun
    $plan['legacyUser'] = Get-FormularlyLegacyUserInstallation -SkipRegistry:([bool]$SkipRegistry -or -not (Test-FormularlyIsWindows))
    if ($NoUninstallEntry) {
        $plan['uninstallKey'] = ''
        $plan['uninstallString'] = ''
    }

    if ($DryRun) {
        $plan['actions'] = @(
            ('copy ' + $exe + ' -> ' + $plan['executable']),
            ('copy app/, data/, office/, examples/, scripts/windows/ -> ' + $target),
            ('write ' + @($plan['registry']).Count + ' registry values under ' + $plan['classesRoot'] + ' and the uninstall key'),
            ('create ' + @($plan['shortcuts']).Count + ' shortcut(s)')
        )
        $json = $plan | ConvertTo-Json -Depth 8
        if ($PlanFile) {
            [void](Write-FormularlyJson -Object $plan -Path $PlanFile)
        } elseif ($DryRunRoot) {
            [void](Write-FormularlyJson -Object $plan -Path (Join-Path $DryRunRoot 'install-plan.json'))
        }
        Write-Output $json
        exit 0
    }

    if (-not (Test-FormularlyIsWindows)) {
        throw 'install.ps1 installs Formularly on Windows. On other systems use the Linux or macOS package, or pass -DryRun to inspect the plan.'
    }
    if ($MachineWide -and -not (Test-FormularlyIsElevated)) {
        throw 'A machine-wide installation writes to HKEY_LOCAL_MACHINE and %ProgramFiles% and needs an elevated PowerShell window (Run as administrator). Run install.ps1 -MachineWide from an elevated PowerShell window, or omit -MachineWide for a per-user installation.'
    }

    Write-Stage ("Installing Formularly " + $version + ' to ' + $target + ' (' + $scope.ToLowerInvariant() + ' scope)')
    foreach ($item in @($plan['files'])) {
        $destination = $item.To
        $parent = [System.IO.Path]::GetDirectoryName($destination)
        if ($parent -and -not (Test-Path -LiteralPath $parent)) {
            New-Item -ItemType Directory -Path $parent -Force | Out-Null
        }
        if ($item.Kind -eq 'directory') {
            if (Test-Path -LiteralPath $destination) { Remove-Item -LiteralPath $destination -Recurse -Force }
            Copy-Item -LiteralPath $item.From -Destination $destination -Recurse -Force
        } else {
            Copy-Item -LiteralPath $item.From -Destination $destination -Force
        }
    }
    [System.IO.File]::WriteAllText(([System.IO.Path]::Combine($target, 'VERSION')), ($version + "`r`n"))

    Write-Stage 'Registering the Formularly.Equation class, .eqe association and formularly:// protocol'
    Write-FormularlyRegistryEntries -Entries @($plan['registry']) -Scope $scope

    $legacyResult = @{
        detected = [bool]($plan['legacyUser']['detected'])
        registrationRemoved = @()
        folderRemoved = $false
        folderKept = ''
    }
    if ($MachineWide -and $plan['legacyUser']['detected']) {
        Write-Stage 'Removing the legacy per-user registration so the machine-wide class is used'
        $legacyCleanup = Remove-FormularlyLegacyUserRegistration
        $legacyResult['registrationRemoved'] = @($legacyCleanup['removed'])
        if ($plan['legacyUser']['folderExists']) {
            if ($CleanLegacyUser -and $plan['legacyUser']['isFormularlyInstallation']) {
                $legacyFolder = Assert-FormularlyRemovalTarget -Path ([string]$plan['legacyUser']['installDir'])
                Remove-Item -LiteralPath $legacyFolder -Recurse -Force
                $legacyResult['folderRemoved'] = $true
            } else {
                $legacyResult['folderKept'] = [string]$plan['legacyUser']['installDir']
            }
        }
    }

    if ($shortcuts) {
        $shell = New-Object -ComObject WScript.Shell
        foreach ($shortcut in $plan['shortcuts']) {
            if ($shortcut.Location -eq 'desktop') {
                if ($MachineWide) {
                    $folder = [Environment]::GetFolderPath('CommonDesktopDirectory')
                } else {
                    $folder = [Environment]::GetFolderPath('Desktop')
                }
            } else {
                if ($MachineWide) {
                    $folder = [Environment]::GetFolderPath('CommonPrograms')
                } else {
                    $folder = [Environment]::GetFolderPath('Programs')
                }
            }
            if (-not $folder) { continue }
            $path = [System.IO.Path]::Combine($folder, $shortcut.Name)
            $link = $shell.CreateShortcut($path)
            $link.TargetPath = $shortcut.Target
            $link.WorkingDirectory = $target
            if ($shortcut.Icon -and (Test-Path -LiteralPath $shortcut.Icon)) {
                $link.IconLocation = ($shortcut.Icon + ',0')
            } else {
                $link.IconLocation = ($shortcut.Target + ',0')
            }
            $link.Save()
        }
    }

    if (-not $NoUninstallEntry) {
        Write-Stage 'Registering the Programs and Features entry'
        Write-FormularlyUninstallEntry -Key $plan['uninstallKey'] -Version $version -InstallDir $target -ExePath $plan['executable'] -UninstallString $plan['uninstallString']
    }

    $verified = $true
    if (-not $SkipVerify) {
        Write-Stage 'Verifying the installed application'
        $versionRun = Invoke-FormularlyProcess -FilePath $plan['executable'] -ArgumentList @('--version')
        $versionOutput = $versionRun.StdOut + $versionRun.StdErr
        if ($versionRun.ExitCode -ne 0 -or $versionOutput -notmatch [regex]::Escape($version)) {
            throw ('Installed application version check failed: ' + $versionOutput)
        }
        if (-not $SkipSelftest) {
            $selfRun = Invoke-FormularlyProcess -FilePath $plan['executable'] -ArgumentList @('selftest')
            $selfOutput = $selfRun.StdOut + $selfRun.StdErr
            if ($selfRun.ExitCode -ne 0 -or $selfOutput -notmatch '19/19 checks passed') {
                throw ('Installed application self-test failed: ' + $selfOutput)
            }
        }
    }

    $result = @{
        ok = $true
        version = $version
        scope = $plan['scope']
        machineWide = [bool]$MachineWide
        installDir = $target
        executable = $plan['executable']
        classesRoot = $plan['classesRoot']
        registryValues = @($plan['registry']).Count
        registryRoots = @($plan['registryRoots'])
        shortcuts = @($plan['shortcuts']).Count
        verified = $verified
        legacyUser = $legacyResult
    }
    if (-not $NoLaunch) {
        Start-Process -FilePath $plan['executable'] -WorkingDirectory $target
        $result['launched'] = $true
    }
    Write-Output ($result | ConvertTo-Json -Depth 6)
    exit 0
} catch {
    [void](Write-FormularlyFailure -ErrorRecord $_ -LogFile $LogFile)
    exit 1
}
