#Requires -Version 5.1
<#
.SYNOPSIS
Register, remove or list a shared-folder add-in catalog for Word and PowerPoint on Windows.

.DESCRIPTION
Writes a TrustedCatalogs entry under HKEY_CURRENT_USER\Software\Microsoft\Office\16.0\WEF\TrustedCatalogs
for a network share that holds the Formularly manifest files. Office then shows the add-ins from that
share under Home > Add-ins > Shared Folder. Only HKEY_CURRENT_USER is changed and no administrator
rights are needed; the share itself must already be reachable (\\server\share\folder).

For a single computer, scripts\office\sideload.ps1 is simpler and needs no share. Use this script when
you want the same catalog for several Windows computers.

.PARAMETER Action
add, remove or status (default: status).

.PARAMETER Url
Network share folder that holds the manifests, for example \\server\share\FormularlyAddins.

.PARAMETER CatalogId
Catalog GUID. Defaults to the fixed Formularly catalog GUID.

.PARAMETER RepoRoot
Formularly checkout folder. Defaults to the folder two levels above this script.

.PARAMETER CopyManifests
Also copy both manifests into the share folder as Formularly-Word.xml and Formularly-PowerPoint.xml.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\office\catalog.ps1 add -Url \\server\share\FormularlyAddins -CopyManifests

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\office\catalog.ps1 status
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('add', 'remove', 'status')]
    [string]$Action = 'status',

    [string]$Url = '',

    [string]$CatalogId = '{6f6f726d-756c-6172-6c79-000000000001}',

    [string]$RepoRoot = '',

    [switch]$CopyManifests
)

$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($RepoRoot)) {
    $RepoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
}
$RepoRoot = [System.IO.Path]::GetFullPath($RepoRoot)

$catalogsKey = 'HKCU:\Software\Microsoft\Office\16.0\WEF\TrustedCatalogs'
$catalogKey = Join-Path $catalogsKey $CatalogId

try {
    switch ($Action) {
        'add' {
            if ([string]::IsNullOrWhiteSpace($Url)) {
                [Console]::Error.WriteLine('catalog.ps1: -Url is required for add, for example -Url \\server\share\FormularlyAddins')
                exit 2
            }
            if (-not ($Url.StartsWith('\\') -or $Url.StartsWith('//'))) {
                [Console]::Error.WriteLine("catalog.ps1: -Url must be a network share path (\\\\server\\share\\folder), got: $Url")
                exit 2
            }
            if (-not (Test-Path -LiteralPath $catalogsKey)) {
                New-Item -Path $catalogsKey -Force | Out-Null
            }
            if (-not (Test-Path -LiteralPath $catalogKey)) {
                New-Item -Path $catalogKey -Force | Out-Null
            }
            New-ItemProperty -LiteralPath $catalogKey -Name 'Id' -Value $CatalogId -PropertyType String -Force | Out-Null
            New-ItemProperty -LiteralPath $catalogKey -Name 'Url' -Value $Url -PropertyType String -Force | Out-Null
            New-ItemProperty -LiteralPath $catalogKey -Name 'Flags' -Value 1 -PropertyType DWord -Force | Out-Null
            Write-Output ("[OK] catalog {0} -> {1}" -f $CatalogId, $Url)

            if ($CopyManifests) {
                $target = $Url
                if (-not (Test-Path -LiteralPath $target)) {
                    New-Item -Path $target -ItemType Directory -Force | Out-Null
                }
                $wordManifest = [System.IO.Path]::Combine($RepoRoot, 'office', 'word-addin', 'manifest.xml')
                $powerPointManifest = [System.IO.Path]::Combine($RepoRoot, 'office', 'powerpoint-addin', 'manifest.xml')
                Copy-Item -LiteralPath $wordManifest -Destination (Join-Path $target 'Formularly-Word.xml') -Force
                Copy-Item -LiteralPath $powerPointManifest -Destination (Join-Path $target 'Formularly-PowerPoint.xml') -Force
                Write-Output ("[OK] manifests copied to {0}" -f $target)
            }
            Write-Output 'Close and reopen Word and PowerPoint. The add-ins appear under Home > Add-ins > Shared Folder.'
        }
        'remove' {
            if (Test-Path -LiteralPath $catalogKey) {
                Remove-Item -LiteralPath $catalogKey -Recurse -Force
                Write-Output ("[OK] removed catalog {0}" -f $CatalogId)
            }
            else {
                Write-Output ("[OK] catalog {0} is not registered" -f $CatalogId)
            }
            Write-Output 'Close and reopen Word and PowerPoint.'
        }
        'status' {
            $found = $false
            if (Test-Path -LiteralPath $catalogsKey) {
                $children = Get-ChildItem -LiteralPath $catalogsKey -ErrorAction SilentlyContinue
                foreach ($child in $children) {
                    $props = Get-ItemProperty -LiteralPath $child.PSPath -ErrorAction SilentlyContinue
                    $entryUrl = [string]$props.Url
                    $marker = ''
                    if ($child.PSChildName -eq $CatalogId) {
                        $found = $true
                        $marker = ' (Formularly)'
                    }
                    Write-Output ("[OK] {0}{1} -> {2}" -f $child.PSChildName, $marker, $entryUrl)
                }
            }
            if (-not $found) {
                Write-Output ("[MISSING] catalog {0} is not registered" -f $CatalogId)
                exit 1
            }
        }
    }
}
catch {
    [Console]::Error.WriteLine("catalog.ps1: " + $_.Exception.Message)
    exit 1
}
exit 0
