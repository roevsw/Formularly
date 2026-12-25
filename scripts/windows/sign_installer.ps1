#requires -Version 5.1
<#
.SYNOPSIS
Signs an MSI package or executable with Authenticode when a certificate is configured.

.DESCRIPTION
Uses signtool.exe from the Windows SDK to sign the files with SHA-256 and an
RFC 3161 timestamp (omit -TimestampUrl or pass an empty value for an offline
signature without a timestamp). Pass either -CertificateThumbprint (a
certificate in the current user's or local machine's personal store) or
-PfxPath with -PfxPassword. No certificate is created or embedded by this
script, and the script never writes a signature when no certificate is
supplied. Each signed file is checked with "signtool verify /pa /v".

Use -DryRun to print the signing plan without requiring signtool or a
certificate. This is useful on Linux and in release checks; it reports
"signed": false and names what a Windows signing run would execute.

.PARAMETER Path
One or more MSI or executable files to sign.

.PARAMETER CertificateThumbprint
SHA-1 thumbprint of a code-signing certificate in the personal store.

.PARAMETER PfxPath
Path to a PFX/P12 code-signing certificate file.

.PARAMETER PfxPassword
Password for the PFX file.

.PARAMETER TimestampUrl
RFC 3161 timestamp server URL.

.PARAMETER Signtool
Optional full path to signtool.exe.

.PARAMETER DryRun
Print the plan as JSON without signing or checking for signtool.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\windows\sign_installer.ps1 -Path dist\Formularly-0.4.1.0-win-x64.msi -CertificateThumbprint 0123456789ABCDEF0123456789ABCDEF01234567
#>
[CmdletBinding(PositionalBinding = $false)]
param(
    [Parameter(Mandatory = $true)][string[]]$Path,
    [string]$CertificateThumbprint = '',
    [string]$PfxPath = '',
    [string]$PfxPassword = '',
    [string]$TimestampUrl = 'https://timestamp.digicert.com',
    [string]$Signtool = '',
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'common.ps1')

function Find-FormularlySigntool {
    param([string]$Explicit = '')
    if ($Explicit) {
        if (Test-Path -LiteralPath $Explicit -PathType Leaf) { return [System.IO.Path]::GetFullPath($Explicit) }
        throw ('signtool.exe not found: ' + $Explicit)
    }
    $command = Get-Command 'signtool.exe' -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    $roots = @()
    if (${env:ProgramFiles(x86)}) { $roots += [System.IO.Path]::Combine(${env:ProgramFiles(x86)}, 'Windows Kits', '10', 'bin') }
    if ($env:ProgramFiles) { $roots += [System.IO.Path]::Combine($env:ProgramFiles, 'Windows Kits', '10', 'bin') }
    $found = @()
    foreach ($root in $roots) {
        if (-not (Test-Path -LiteralPath $root)) { continue }
        foreach ($version in @(Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending)) {
            foreach ($arch in @('x64', 'x86', 'arm64')) {
                $candidate = [System.IO.Path]::Combine($version.FullName, $arch, 'signtool.exe')
                if (Test-Path -LiteralPath $candidate -PathType Leaf) { $found += $candidate }
            }
        }
    }
    if ($found.Count -gt 0) { return $found[0] }
    return ''
}

try {
    $signingFiles = @()
    foreach ($item in $Path) {
        $full = [System.IO.Path]::GetFullPath($item)
        if (-not (Test-Path -LiteralPath $full -PathType Leaf)) {
            throw ('File to sign not found: ' + $full)
        }
        $signingFiles += $full
    }
    $hasThumbprint = (-not [string]::IsNullOrWhiteSpace($CertificateThumbprint))
    $hasPfx = (-not [string]::IsNullOrWhiteSpace($PfxPath))
    if ($hasThumbprint -and $hasPfx) {
        throw 'Pass either -CertificateThumbprint or -PfxPath, not both.'
    }
    if ($hasPfx -and -not (Test-Path -LiteralPath $PfxPath -PathType Leaf)) {
        throw ('PFX certificate not found: ' + $PfxPath)
    }
    $tool = ''
    try { $tool = Find-FormularlySigntool -Explicit $Signtool } catch { $tool = '' }
    $plan = @{
        ok = $true
        dryRun = [bool]$DryRun
        signed = $false
        files = $signingFiles
        certificateConfigured = ($hasThumbprint -or $hasPfx)
        certificateKind = if ($hasThumbprint) { 'thumbprint' } elseif ($hasPfx) { 'pfx' } else { 'none' }
        signtool = $tool
        timestampUrl = $TimestampUrl
        verifiedFiles = @()
    }
    if ($DryRun) {
        Write-Output ($plan | ConvertTo-Json -Depth 5)
        exit 0
    }
    if (-not (Test-FormularlyIsWindows)) {
        throw 'Signing with signtool.exe requires Windows. Use -DryRun to inspect the signing plan on other systems.'
    }
    if (-not ($hasThumbprint -or $hasPfx)) {
        throw 'No code-signing certificate is configured. Pass -CertificateThumbprint or -PfxPath, or build without -Sign. No signature is created without a certificate.'
    }
    if (-not $tool) {
        throw 'signtool.exe was not found. Install the Windows SDK or pass -Signtool <path>.'
    }
    foreach ($file in $signingFiles) {
        $arguments = @('sign', '/fd', 'SHA256')
        if (-not [string]::IsNullOrWhiteSpace($TimestampUrl)) {
            $arguments += @('/tr', $TimestampUrl, '/td', 'SHA256')
        }
        if ($hasThumbprint) {
            $arguments += @('/sha1', $CertificateThumbprint)
        } else {
            $arguments += @('/f', [System.IO.Path]::GetFullPath($PfxPath))
            if ($PfxPassword) { $arguments += @('/p', $PfxPassword) }
        }
        $arguments += $file
        $output = & $tool @arguments 2>&1
        if ($LASTEXITCODE -ne 0) {
            throw ('signtool failed for ' + $file + ': ' + ((@($output) | ForEach-Object { [string]$_ }) -join ' '))
        }
        $verifyOutput = & $tool verify /pa /v $file 2>&1
        if ($LASTEXITCODE -ne 0) {
            throw ('signtool verify failed for ' + $file + ': ' + ((@($verifyOutput) | ForEach-Object { [string]$_ }) -join ' '))
        }
        $verified = @()
        if ($plan.ContainsKey('verifiedFiles')) { $verified = @($plan['verifiedFiles']) }
        $plan['verifiedFiles'] = @($verified) + @($file)
    }
    $plan['signed'] = $true
    Write-Output ($plan | ConvertTo-Json -Depth 5)
    exit 0
} catch {
    [void](Write-FormularlyFailure -ErrorRecord $_)
    exit 1
}
