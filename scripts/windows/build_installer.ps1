#requires -Version 5.1
<#
.SYNOPSIS
Builds the standard per-machine Windows Installer package (MSI) for Formularly.

.DESCRIPTION
Calls scripts\windows\build_msi.py, which creates a single MSI file containing
the native executables, app/, data/, office/, examples/, the Windows scripts
(including check-ole.ps1), the icon, both COM registry views, Start menu and
desktop shortcuts, Add/Remove Programs entries, the Upgrade table and the
local-data cleanup helper DLL (formularly_uninstall_ca.dll, embedded in the
Binary table as a deferred custom action). The MSI is written to build\windows
by default.

When -Sign is given, the script first signs the binaries supplied with
-Binary, -DesktopBinary and -RemoveDataBinary (when present) and then signs the finished MSI
through sign_installer.ps1; every signature is verified with signtool.exe.
-SignBinaries is still accepted for compatibility and is implied by -Sign.
A certificate must be configured with -CertificateThumbprint or -PfxPath;
without one the build stops instead of writing an unsigned or invented
signature. Use -DryRun to validate the package and print the plan without
writing files or calling signtool.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\windows\build_installer.ps1

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\windows\build_installer.ps1 -DryRun

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\windows\build_installer.ps1 -Sign -CertificateThumbprint 0123456789ABCDEF0123456789ABCDEF01234567
#>
[CmdletBinding()]
param(
    [string]$SourceDir = '',
    [string]$Binary = '',
    [string]$DesktopBinary = '',
    [string]$ConsoleBinary = '',
    [string]$RemoveDataBinary = '',
    [string]$Output = '',
    [ValidateSet('x64', 'arm64')][string]$Platform = 'x64',
    [string]$Plan = '',
    [string]$Python = '',
    [string]$Json = '',
    [switch]$NoCompress,
    [switch]$Sign,
    [switch]$SignBinaries,
    [string]$CertificateThumbprint = '',
    [string]$PfxPath = '',
    [string]$PfxPassword = '',
    [string]$TimestampUrl = 'https://timestamp.digicert.com',
    [string]$Signtool = '',
    [switch]$DryRun,
    [switch]$Quiet
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

function Find-FormularlyPython {
    param([string]$Explicit = '')
    if ($Explicit) {
        if (-not (Test-Path -LiteralPath $Explicit -PathType Leaf)) { throw ('Python not found: ' + $Explicit) }
        return @{ Program = [System.IO.Path]::GetFullPath($Explicit); Prefix = @() }
    }
    # Each candidate is run once: on Windows "python3" and "python" can be the
    # Microsoft Store placeholders, which exist on PATH but only print a hint.
    $candidates = @()
    $launcher = Get-Command 'py' -ErrorAction SilentlyContinue
    if ($launcher) { $candidates += , @{ Program = $launcher.Source; Prefix = @('-3') } }
    foreach ($name in @('python3', 'python')) {
        foreach ($command in @(Get-Command $name -All -ErrorAction SilentlyContinue)) {
            $candidates += , @{ Program = $command.Source; Prefix = @() }
        }
    }
    foreach ($candidate in $candidates) {
        $probe = @($candidate.Prefix) + @('-c', 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)')
        try {
            & $candidate.Program @probe 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) { return $candidate }
        } catch {
        }
    }
    throw 'Python 3.10 or newer was not found (the Microsoft Store placeholders do not count). Install Python or pass -Python <path>.'
}

try {
    $source = Get-FormularlySourceRoot -Start $SourceDir
    $pythonInfo = Find-FormularlyPython -Explicit $Python
    $pythonScript = Join-Path $PSScriptRoot 'build_msi.py'
    if (-not (Test-Path -LiteralPath $pythonScript -PathType Leaf)) {
        throw ('MSI generator not found: ' + $pythonScript)
    }

    $resolvedBinary = ''
    if ($Binary) {
        if (-not (Test-Path -LiteralPath $Binary -PathType Leaf)) { throw ('Executable not found: ' + $Binary) }
        $resolvedBinary = [System.IO.Path]::GetFullPath($Binary)
    }
    $resolvedDesktop = ''
    if ($DesktopBinary) {
        if (-not (Test-Path -LiteralPath $DesktopBinary -PathType Leaf)) { throw ('Desktop executable not found: ' + $DesktopBinary) }
        $resolvedDesktop = [System.IO.Path]::GetFullPath($DesktopBinary)
    }
    $resolvedConsole = ''
    if ($ConsoleBinary) {
        if (-not (Test-Path -LiteralPath $ConsoleBinary -PathType Leaf)) { throw ('Console launcher not found: ' + $ConsoleBinary) }
        $resolvedConsole = [System.IO.Path]::GetFullPath($ConsoleBinary)
    }
    $resolvedRemoveData = ''
    if ($RemoveDataBinary) {
        if (-not (Test-Path -LiteralPath $RemoveDataBinary -PathType Leaf)) { throw ('Uninstall helper DLL not found: ' + $RemoveDataBinary) }
        $resolvedRemoveData = [System.IO.Path]::GetFullPath($RemoveDataBinary)
    } else {
        $resolvedRemoveData = Find-FormularlyExecutable -SourceRoot $source -Name 'formularly_uninstall_ca.dll'
    }

    $signPlan = @{
        requested = [bool]$Sign
        binariesRequested = [bool]($Sign -or $SignBinaries)
        certificateConfigured = ((-not [string]::IsNullOrWhiteSpace($CertificateThumbprint)) -or (-not [string]::IsNullOrWhiteSpace($PfxPath)))
        timestampUrl = $TimestampUrl
        signed = $false
        signedFiles = @()
    }

    if ($Sign -and -not $DryRun) {
        if (-not $signPlan.certificateConfigured) {
            throw 'No code-signing certificate is configured. Pass -CertificateThumbprint or -PfxPath, or omit -Sign. No signature is written without a certificate.'
        }
        # Sign the programs first, then the MSI that contains them. -Sign always
        # covers the executables supplied with -Binary and -DesktopBinary;
        # -SignBinaries is accepted for compatibility with older commands.
        $toSign = @()
        if ($resolvedBinary) { $toSign += $resolvedBinary }
        if ($resolvedDesktop) { $toSign += $resolvedDesktop }
        if ($resolvedRemoveData) { $toSign += $resolvedRemoveData }
        if ($toSign.Count -gt 0) {
            $signScript = Join-Path $PSScriptRoot 'sign_installer.ps1'
            & $signScript -Path $toSign -CertificateThumbprint $CertificateThumbprint -PfxPath $PfxPath -PfxPassword $PfxPassword -TimestampUrl $TimestampUrl -Signtool $Signtool | Out-Null
            if ($LASTEXITCODE -ne 0) { throw 'Signing the executables failed.' }
            $signPlan['signedFiles'] = @($toSign)
        }
    }

    $arguments = @()
    $arguments += $pythonInfo.Prefix
    $arguments += @($pythonScript, '--source-dir', $source, '--platform', $Platform)
    if ($resolvedBinary) { $arguments += @('--binary', $resolvedBinary) }
    if ($resolvedDesktop) { $arguments += @('--desktop-binary', $resolvedDesktop) }
    if ($resolvedConsole) { $arguments += @('--console-binary', $resolvedConsole) }
    if ($resolvedRemoveData) { $arguments += @('--remove-data-binary', $resolvedRemoveData) }
    if ($Output) { $arguments += @('--output', [System.IO.Path]::GetFullPath($Output)) }
    if ($Plan) { $arguments += @('--plan', [System.IO.Path]::GetFullPath($Plan)) }
    if ($NoCompress) { $arguments += '--no-compress' }
    if ($DryRun) { $arguments += '--dry-run' }
    if ($Json) { $arguments += @('--json', [System.IO.Path]::GetFullPath($Json)) }

    $rawOutput = & $pythonInfo.Program @arguments 2>&1
    $exitCode = $LASTEXITCODE
    $text = (@($rawOutput) | ForEach-Object { [string]$_ }) -join "`n"
    if ($exitCode -ne 0) {
        throw ('MSI build failed: ' + $text.Trim())
    }
    $summary = $null
    try {
        $summary = $text | ConvertFrom-Json
    } catch {
        throw ('Could not read the MSI generator summary: ' + $text)
    }
    if (-not $summary.ok) {
        throw 'The MSI generator reported a validation failure.'
    }
    if ($Sign -and -not $DryRun) {
        $msiPath = [string]$summary.output
        $signScript = Join-Path $PSScriptRoot 'sign_installer.ps1'
        & $signScript -Path @($msiPath) -CertificateThumbprint $CertificateThumbprint -PfxPath $PfxPath -PfxPassword $PfxPassword -TimestampUrl $TimestampUrl -Signtool $Signtool | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Signing the MSI failed.' }
        $summary | Add-Member -NotePropertyName signed -NotePropertyValue $true -Force
        $signPlan['signed'] = $true
        $signPlan['signedFiles'] = @($signPlan['signedFiles']) + @($msiPath)
    } else {
        $summary | Add-Member -NotePropertyName signed -NotePropertyValue $false -Force
    }
    $summary | Add-Member -NotePropertyName signing -NotePropertyValue $signPlan -Force
    $result = $summary | ConvertTo-Json -Depth 8
    if ($Json) {
        $jsonPath = [System.IO.Path]::GetFullPath($Json)
        $parent = [System.IO.Path]::GetDirectoryName($jsonPath)
        if ($parent -and -not (Test-Path -LiteralPath $parent)) { [void](New-Item -ItemType Directory -Path $parent -Force) }
        [System.IO.File]::WriteAllText($jsonPath, ($result + "`n"), (New-Object System.Text.UTF8Encoding($false)))
    }
    if (-not $Quiet) {
        Write-Output $result
    }
    exit 0
} catch {
    [void](Write-FormularlyFailure -ErrorRecord $_)
    exit 1
}
