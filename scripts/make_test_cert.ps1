#requires -Version 5.1
<#
.SYNOPSIS
Create a disposable code-signing certificate for local signing tests on Windows.

.DESCRIPTION
Creates a self-signed code-signing certificate in the current user's personal
certificate store, exports it as a PKCS#12 bundle and DER/PEM certificate, and
optionally trusts it for the current user so signtool verify / Get-AuthenticodeSignature
accept test-signed files.  Never use this certificate for published releases.

.PARAMETER OutDir
Directory that receives formularly-test-codesign.pfx, .cer and .pem.

.PARAMETER Trust
Add the test certificate to the current user's Trusted Root and Trusted Publisher
stores.  Windows may show a confirmation dialog for the root store.

.PARAMETER Uninstall
Remove test certificates matching -Subject from the current user's stores and
exit without creating files.

.EXAMPLE
.\make_test_cert.ps1 -OutDir certs\test -Trust

.EXAMPLE
.\make_test_cert.ps1 -Uninstall
#>
[CmdletBinding()]
param(
    [string]$OutDir = '.\formularly-test-cert',
    [string]$Subject = 'CN=Formularly Test Code Signing, O=Formularly Test',
    [int]$DaysValid = 365,
    [string]$PfxPassword = 'formularly-test',
    [switch]$Trust,
    [switch]$Force,
    [switch]$Uninstall
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
try {
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
} catch {
}

function Get-MatchingCertificates {
    param([string]$StoreLocation)
    $store = Get-ChildItem -Path $StoreLocation -ErrorAction SilentlyContinue
    if ($null -eq $store) { return @() }
    return @($store | Where-Object { $_.Subject -eq $Subject })
}

try {
    if ($Uninstall) {
        $removed = 0
        foreach ($location in @('Cert:\CurrentUser\My', 'Cert:\CurrentUser\Root', 'Cert:\CurrentUser\TrustedPublisher')) {
            if (-not (Test-Path -LiteralPath $location)) { continue }
            $foundCerts = Get-MatchingCertificates -StoreLocation $location
            foreach ($cert in $foundCerts) {
                Remove-Item -LiteralPath (Join-Path $location $cert.Thumbprint) -Force -ErrorAction SilentlyContinue
                $removed++
            }
        }
        Write-Host "Removed $removed test certificate store entry(ies) for '$Subject'."
        exit 0
    }

    $newSelfSigned = Get-Command New-SelfSignedCertificate -ErrorAction SilentlyContinue
    if ($null -eq $newSelfSigned) {
        throw "New-SelfSignedCertificate is not available. Run this script in Windows PowerShell on Windows, or use scripts/make_test_cert.sh where OpenSSL is installed."
    }
    if ($DaysValid -lt 1) {
        throw "DaysValid must be a positive integer."
    }

    if (Test-Path -LiteralPath $OutDir) {
        $existing = @(Get-ChildItem -LiteralPath $OutDir -File -ErrorAction SilentlyContinue)
        if ($existing.Count -gt 0 -and -not $Force) {
            throw "Output directory is not empty: $OutDir. Pass -Force to replace the test certificate files."
        }
    } else {
        New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
    }
    $OutDir = (Resolve-Path -LiteralPath $OutDir).Path

    $notAfter = (Get-Date).AddDays($DaysValid)
    $cert = New-SelfSignedCertificate `
        -Type CodeSigningCert `
        -Subject $Subject `
        -KeyAlgorithm RSA `
        -KeyLength 3072 `
        -HashAlgorithm SHA256 `
        -KeyExportPolicy Exportable `
        -CertStoreLocation 'Cert:\CurrentUser\My' `
        -NotAfter $notAfter

    $securePassword = ConvertTo-SecureString -String $PfxPassword -AsPlainText -Force
    $pfxPath = Join-Path $OutDir 'formularly-test-codesign.pfx'
    $cerPath = Join-Path $OutDir 'formularly-test-codesign.cer'
    $pemPath = Join-Path $OutDir 'formularly-test-codesign.pem'

    Export-PfxCertificate -Cert $cert -FilePath $pfxPath -Password $securePassword | Out-Null
    Export-Certificate -Cert $cert -FilePath $cerPath | Out-Null
    $base64 = [Convert]::ToBase64String($cert.RawData, [System.Base64FormattingOptions]::InsertLineBreaks)
    $pem = "-----BEGIN CERTIFICATE-----`r`n$base64`r`n-----END CERTIFICATE-----`r`n"
    [System.IO.File]::WriteAllText($pemPath, $pem, (New-Object System.Text.UTF8Encoding($false)))

    $trusted = @()
    if ($Trust) {
        foreach ($location in @('Cert:\CurrentUser\Root', 'Cert:\CurrentUser\TrustedPublisher')) {
            Import-Certificate -FilePath $cerPath -CertStoreLocation $location | Out-Null
            $trusted += $location
        }
    }

    Write-Host "Test code-signing certificate created."
    Write-Host "  subject:    $($cert.Subject)"
    Write-Host "  thumbprint: $($cert.Thumbprint)"
    Write-Host "  expires:    $($cert.NotAfter.ToString('yyyy-MM-dd HH:mm:ss'))"
    Write-Host "  pfx:        $pfxPath"
    Write-Host "  cer:        $cerPath"
    Write-Host "  pem:        $pemPath"
    if ($trusted.Count -gt 0) {
        Write-Host "  trusted:    $($trusted -join ', ')"
    } else {
        Write-Host "  trusted:    no (use -Trust or pass the certificate to signtool /f for test signing)"
    }
    exit 0
} catch {
    [Console]::Error.WriteLine("error: " + $_.Exception.Message)
    exit 1
}
