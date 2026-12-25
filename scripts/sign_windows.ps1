#requires -Version 5.1
<#
.SYNOPSIS
Sign Windows executables, DLLs and installers with an Authenticode signature.

.DESCRIPTION
Wraps signtool.exe from the Windows SDK.  Provide either a PKCS#12 bundle
(-PfxPath with -PfxPassword or the FORMULARLY_SIGN_PFX_PASSWORD environment
variable) or the thumbprint of a certificate already in the current user's
personal store (-Thumbprint).

.PARAMETER Path
Files, directories or wildcard patterns to sign.  Directories are searched for
.exe, .msi and .dll files (recursively when -Recurse is used).

.EXAMPLE
.\sign_windows.ps1 -Path dist\desktop\*.exe -Thumbprint 0123456789ABCDEF0123456789ABCDEF01234567

.EXAMPLE
$env:FORMULARLY_SIGN_PFX_PASSWORD = 'secret'
.\sign_windows.ps1 -Path dist\desktop -Recurse -PfxPath certs\codesign.pfx
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string[]]$Path,
    [string]$PfxPath,
    [string]$PfxPassword,
    [string]$PfxPasswordEnv = 'FORMULARLY_SIGN_PFX_PASSWORD',
    [string]$Thumbprint,
    [string]$TimestampUrl = 'http://timestamp.digicert.com',
    [string]$Signtool,
    [string]$Description = 'Formularly',
    [string]$Url = '',
    [switch]$SkipTimestamp,
    [switch]$SkipVerify,
    [switch]$VerifyOnly,
    [switch]$Recurse
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
try {
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
} catch {
}

function Resolve-TargetFiles {
    param(
        [string[]]$Inputs,
        [switch]$Recurse
    )
    $files = New-Object System.Collections.Generic.List[string]
    foreach ($item in $Inputs) {
        if ([string]::IsNullOrWhiteSpace($item)) { continue }
        $resolved = @()
        if (Test-Path -LiteralPath $item) {
            $resolved = @(Resolve-Path -LiteralPath $item)
        } elseif ($item.Contains('*') -or $item.Contains('?')) {
            $resolved = @(Resolve-Path -Path $item -ErrorAction SilentlyContinue)
            if ($resolved.Count -eq 0) {
                throw "No files match pattern: $item"
            }
        } else {
            throw "File or directory not found: $item"
        }
        foreach ($entry in $resolved) {
            $candidate = $entry.Path
            if (Test-Path -LiteralPath $candidate -PathType Container) {
                $children = @(Get-ChildItem -LiteralPath $candidate -File -Recurse:$Recurse)
                foreach ($child in $children) {
                    $extension = $child.Extension.ToLowerInvariant()
                    if ($extension -eq '.exe' -or $extension -eq '.msi' -or $extension -eq '.dll') {
                        $files.Add($child.FullName)
                    }
                }
            } else {
                $files.Add($candidate)
            }
        }
    }
    $unique = New-Object System.Collections.Generic.List[string]
    foreach ($file in $files) {
        $duplicate = $false
        foreach ($existing in $unique) {
            if ([string]::Equals($existing, $file, [System.StringComparison]::OrdinalIgnoreCase)) {
                $duplicate = $true
                break
            }
        }
        if (-not $duplicate) {
            $unique.Add($file)
        }
    }
    $result = $unique.ToArray()
    $result = @($result | Sort-Object)
    return $result
}

function Find-Signtool {
    param([string]$Explicit)
    if (-not [string]::IsNullOrWhiteSpace($Explicit)) {
        if (Test-Path -LiteralPath $Explicit) {
            return (Resolve-Path -LiteralPath $Explicit).Path
        }
        $command = Get-Command $Explicit -ErrorAction SilentlyContinue
        if ($null -ne $command) {
            return $command.Source
        }
        throw "signtool not found: $Explicit"
    }
    foreach ($name in @('signtool.exe', 'signtool')) {
        $command = Get-Command $name -ErrorAction SilentlyContinue
        if ($null -ne $command) {
            return $command.Source
        }
    }
    $roots = New-Object System.Collections.Generic.List[string]
    $x86 = [Environment]::GetEnvironmentVariable('ProgramFiles(x86)')
    if (-not [string]::IsNullOrWhiteSpace($x86)) {
        $roots.Add((Join-Path $x86 'Windows Kits\10\bin'))
    }
    if (-not [string]::IsNullOrWhiteSpace($env:ProgramFiles)) {
        $roots.Add((Join-Path $env:ProgramFiles 'Windows Kits\10\bin'))
    }
    foreach ($root in $roots) {
        if (-not (Test-Path -LiteralPath $root)) { continue }
        $versionDirs = @(Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending)
        foreach ($versionDir in $versionDirs) {
            foreach ($arch in @('x64', 'x86', 'arm64')) {
                $candidate = Join-Path (Join-Path $versionDir.FullName $arch) 'signtool.exe'
                if (Test-Path -LiteralPath $candidate) {
                    return $candidate
                }
            }
        }
    }
    throw "signtool.exe was not found. Install the Windows SDK or pass -Signtool <path>."
}

function Invoke-Tool {
    param(
        [string]$Executable,
        [string[]]$Arguments
    )
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = & $Executable @Arguments 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    if ($null -ne $output) {
        foreach ($line in @($output)) {
            Write-Host ("  " + [string]$line)
        }
    }
    return $code
}

try {
    $usePfx = -not [string]::IsNullOrWhiteSpace($PfxPath)
    $useThumbprint = -not [string]::IsNullOrWhiteSpace($Thumbprint)
    if ($usePfx -and $useThumbprint) {
        throw "Use either -PfxPath or -Thumbprint, not both."
    }
    if (-not $usePfx -and -not $useThumbprint) {
        $envThumbprint = [Environment]::GetEnvironmentVariable('FORMULARLY_SIGN_THUMBPRINT')
        if (-not [string]::IsNullOrWhiteSpace($envThumbprint)) {
            $Thumbprint = $envThumbprint
            $useThumbprint = $true
        }
    }
    if (-not $usePfx -and -not $useThumbprint) {
        throw "Provide -PfxPath with a password (or $PfxPasswordEnv), or -Thumbprint."
    }

    $passwordValue = ''
    if ($usePfx) {
        if (-not (Test-Path -LiteralPath $PfxPath)) {
            throw "PKCS#12 bundle not found: $PfxPath"
        }
        $PfxPath = (Resolve-Path -LiteralPath $PfxPath).Path
        if ($PSBoundParameters.ContainsKey('PfxPassword')) {
            $passwordValue = $PfxPassword
        } else {
            $fromEnv = [Environment]::GetEnvironmentVariable($PfxPasswordEnv)
            if (-not [string]::IsNullOrEmpty($fromEnv)) {
                $passwordValue = $fromEnv
            } else {
                throw "No PKCS#12 password supplied. Pass -PfxPassword, set $PfxPasswordEnv, or import the certificate and use -Thumbprint."
            }
        }
    } else {
        $normalized = ($Thumbprint -replace '[^0-9A-Fa-f]', '').ToUpperInvariant()
        if ($normalized.Length -ne 40) {
            throw "Thumbprint must contain 40 hexadecimal characters (received $($normalized.Length))."
        }
        $Thumbprint = $normalized
    }

    $tool = Find-Signtool -Explicit $Signtool
    $files = @(Resolve-TargetFiles -Inputs $Path -Recurse:$Recurse)
    if ($files.Count -eq 0) {
        throw "No files matched: $($Path -join ', ')"
    }

    if (-not $VerifyOnly) {
        $common = New-Object System.Collections.Generic.List[string]
        $common.Add('sign')
        $common.Add('/fd')
        $common.Add('sha256')
        if (-not $SkipTimestamp) {
            if ([string]::IsNullOrWhiteSpace($TimestampUrl)) {
                throw "TimestampUrl cannot be empty; use -SkipTimestamp to omit the timestamp."
            }
            $common.Add('/tr')
            $common.Add($TimestampUrl)
            $common.Add('/td')
            $common.Add('sha256')
        }
        if (-not [string]::IsNullOrWhiteSpace($Description)) {
            $common.Add('/d')
            $common.Add($Description)
        }
        if (-not [string]::IsNullOrWhiteSpace($Url)) {
            $common.Add('/du')
            $common.Add($Url)
        }
        if ($usePfx) {
            $common.Add('/f')
            $common.Add($PfxPath)
            if (-not [string]::IsNullOrEmpty($passwordValue)) {
                $common.Add('/p')
                $common.Add($passwordValue)
            }
        } else {
            $common.Add('/sha1')
            $common.Add($Thumbprint)
        }
        foreach ($file in $files) {
            $arguments = @($common.ToArray()) + @($file)
            Write-Host "Signing $file"
            $code = Invoke-Tool -Executable $tool -Arguments $arguments
            if ($code -ne 0) {
                throw "signtool sign failed for $file (exit code $code)"
            }
            Write-Host "[signed] $file"
        }
    }

    if (-not $SkipVerify) {
        foreach ($file in $files) {
            $verifyArgs = @('verify', '/pa', '/v', $file)
            Write-Host "Verifying $file"
            $code = Invoke-Tool -Executable $tool -Arguments $verifyArgs
            if ($code -ne 0) {
                throw "signtool verify failed for $file (exit code $code). For a test certificate run make_test_cert.ps1 -Trust first."
            }
            Write-Host "[verified] $file"
        }
    }

    Write-Host "Processed $($files.Count) file(s)."
    exit 0
} catch {
    [Console]::Error.WriteLine("error: " + $_.Exception.Message)
    exit 1
}
