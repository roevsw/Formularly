#Requires -Version 5.1
<#
.SYNOPSIS
Register, remove or inspect the Formularly add-in manifests for Word and PowerPoint on Windows.

.DESCRIPTION
Word and PowerPoint on Windows read developer add-ins from the current user's
Office "wef" developer registry key. This script writes one string value per
manifest (named by the manifest Id, pointing at the manifest file) so the
Formularly add-in appears on the ribbon without a shared folder catalog.
No administrator rights are needed and only HKEY_CURRENT_USER is changed.

.PARAMETER Action
install, uninstall or status (default: status).

.PARAMETER App
word, powerpoint or both (default: both).

.PARAMETER RepoRoot
Formularly checkout folder. Defaults to the folder two levels above this script.

.PARAMETER CertPath
Certificate file to trust with -TrustCert. Defaults to localhost-cert.cer in the per-user certificate folder (FORMULARLY_TLS_DIR, FORMULARLY_HOME\data\certificates, or %LOCALAPPDATA%\Formularly\certificates).

.PARAMETER TrustCert
Also add the local HTTPS development certificate to CurrentUser\Root.
Windows shows a security warning dialog; choose Yes.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\office\sideload.ps1 install

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\office\sideload.ps1 install -TrustCert

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\office\sideload.ps1 status
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('install', 'uninstall', 'status')]
    [string]$Action = 'status',

    [ValidateSet('word', 'powerpoint', 'both')]
    [string]$App = 'both',

    [string]$RepoRoot = '',

    [string]$CertPath = '',

    [switch]$TrustCert
)

$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($RepoRoot)) {
    $RepoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
}
$RepoRoot = [System.IO.Path]::GetFullPath($RepoRoot)
$developerKey = 'HKCU:\Software\Microsoft\Office\16.0\Wef\Developer'

function Get-ManifestId {
    param([string]$Path)
    $text = [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8)
    $match = [System.Text.RegularExpressions.Regex]::Match($text, '<Id>\s*([^<\s]+)\s*</Id>')
    if (-not $match.Success) {
        throw "No <Id> element found in $Path"
    }
    $id = $match.Groups[1].Value
    $guid = [guid]::Empty
    if (-not [guid]::TryParse($id, [ref]$guid)) {
        throw "Manifest id is not a GUID: $id"
    }
    return $id
}

function Get-ManifestEntries {
    $entries = @(
        @{ Name = 'word'; Path = [System.IO.Path]::Combine($RepoRoot, 'office', 'word-addin', 'manifest.xml') },
        @{ Name = 'powerpoint'; Path = [System.IO.Path]::Combine($RepoRoot, 'office', 'powerpoint-addin', 'manifest.xml') }
    )
    if ($App -ne 'both') {
        $entries = @($entries | Where-Object { $_.Name -eq $App })
    }
    return $entries
}

function Get-RegisteredManifest {
    param([string]$Id)
    if (-not (Test-Path -LiteralPath $developerKey)) {
        return ''
    }
    $props = Get-ItemProperty -LiteralPath $developerKey -ErrorAction SilentlyContinue
    if ($null -eq $props) {
        return ''
    }
    $prop = $props.PSObject.Properties[$Id]
    if ($null -eq $prop) {
        return ''
    }
    return [string]$prop.Value
}

$exitCode = 0

try {
    $entries = Get-ManifestEntries
    foreach ($entry in $entries) {
        $name = $entry.Name
        $manifest = $entry.Path
        if (-not (Test-Path -LiteralPath $manifest -PathType Leaf)) {
            Write-Output ("[FAIL] {0}: manifest not found: {1}" -f $name, $manifest)
            $exitCode = 1
            continue
        }
        $id = Get-ManifestId -Path $manifest
        $registered = Get-RegisteredManifest -Id $id
        switch ($Action) {
            'install' {
                if (-not (Test-Path -LiteralPath $developerKey)) {
                    New-Item -Path $developerKey -Force | Out-Null
                }
                New-ItemProperty -LiteralPath $developerKey -Name $id -Value $manifest -PropertyType String -Force | Out-Null
                Write-Output ("[OK] {0}: registered manifest {1} -> {2}" -f $name, $id, $manifest)
            }
            'uninstall' {
                if ($registered -ne '') {
                    Remove-ItemProperty -LiteralPath $developerKey -Name $id -ErrorAction SilentlyContinue
                    Write-Output ("[OK] {0}: removed manifest {1}" -f $name, $id)
                }
                else {
                    Write-Output ("[OK] {0}: no sideloaded manifest {1} to remove" -f $name, $id)
                }
            }
            'status' {
                if ($registered -ne '') {
                    if (Test-Path -LiteralPath $registered -PathType Leaf) {
                        Write-Output ("[OK] {0}: installed ({1} -> {2})" -f $name, $id, $registered)
                    }
                    else {
                        Write-Output ("[WARN] {0}: registered for {1} but the manifest file is missing: {2}" -f $name, $id, $registered)
                        $exitCode = 1
                    }
                }
                else {
                    Write-Output ("[MISSING] {0}: manifest {1} is not registered" -f $name, $id)
                    $exitCode = 1
                }
            }
        }
    }

    if ($TrustCert) {
        $certDir = ''
        if ($env:FORMULARLY_TLS_DIR -and $env:FORMULARLY_TLS_DIR.Trim()) {
            $certDir = $env:FORMULARLY_TLS_DIR
        }
        elseif ($env:FORMULARLY_HOME -and $env:FORMULARLY_HOME.Trim()) {
            $certDir = [System.IO.Path]::Combine($env:FORMULARLY_HOME, 'data', 'certificates')
        }
        elseif ($env:LOCALAPPDATA) {
            $certDir = [System.IO.Path]::Combine($env:LOCALAPPDATA, 'Formularly', 'certificates')
        }
        else {
            $certDir = [System.IO.Path]::Combine([Environment]::GetFolderPath('LocalApplicationData'), 'Formularly', 'certificates')
        }
        if ([string]::IsNullOrWhiteSpace($CertPath)) {
            $CertPath = [System.IO.Path]::Combine($certDir, 'localhost-cert.cer')
        }
        if (-not (Test-Path -LiteralPath $CertPath -PathType Leaf)) {
            $pem = [System.IO.Path]::Combine($certDir, 'localhost-cert.pem')
            if (Test-Path -LiteralPath $pem -PathType Leaf) {
                $CertPath = $pem
            }
            else {
                [Console]::Error.WriteLine("Certificate not found: $CertPath")
                [Console]::Error.WriteLine('Run: python scripts\office\office_cert.py ensure')
                exit 1
            }
        }
        Write-Output 'Adding the development certificate to CurrentUser\Root. Choose Yes on the Windows security warning.'
        $certOutput = & certutil.exe -user -addstore Root $CertPath 2>&1
        if ($LASTEXITCODE -ne 0) {
            [Console]::Error.WriteLine(("certutil failed with exit code {0}: {1}" -f $LASTEXITCODE, ($certOutput -join ' ')))
            exit 1
        }
        Write-Output ("[OK] certificate trusted: {0}" -f $CertPath)
    }
}
catch {
    [Console]::Error.WriteLine("sideload.ps1: " + $_.Exception.Message)
    exit 1
}

if ($Action -eq 'install') {
    Write-Output 'Quit and reopen Word and PowerPoint. The add-in appears on the Equations tab or under Home > Add-ins.'
    Write-Output 'If the ribbon does not change after updating a manifest, clear the Office cache:'
    Write-Output '  Remove-Item "$env:LOCALAPPDATA\Microsoft\Office\16.0\Wef\*" -Recurse -Force'
}
if ($Action -eq 'uninstall') {
    Write-Output 'Quit and reopen Word and PowerPoint so the add-in is unloaded.'
}
exit $exitCode
