#requires -Version 5.1
<#
.SYNOPSIS
Sign or verify SHA256SUMS / SHA512SUMS files on Windows with GnuPG and/or minisign.

.DESCRIPTION
Signs each checksum file in the given release directories, writing
<checksum-file>.asc (OpenPGP) and/or <checksum-file>.minisig (minisign).  With
-Verify, checks the signatures that exist.  With -Generate, first runs
formularly_release.py checksums on each directory.

.EXAMPLE
.\sign_checksums.ps1 -Path dist\release -Generate -GpgKey 0123456789ABCDEF

.EXAMPLE
.\sign_checksums.ps1 -Path dist\release -Verify -MinisignPublicKey keys\formularly.pub
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string[]]$Path,
    [string]$GpgKey,
    [string]$GpgPath = 'gpg',
    [string]$MinisignKey,
    [string]$MinisignPublicKey,
    [string]$MinisignPath = 'minisign',
    [string]$Python,
    [switch]$Generate,
    [switch]$Verify,
    [switch]$NoGpg,
    [switch]$NoMinisign
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
try {
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
} catch {
}

function Resolve-Tool {
    param([string]$Name)
    if (Test-Path -LiteralPath $Name) {
        return (Resolve-Path -LiteralPath $Name).Path
    }
    $command = Get-Command $Name -ErrorAction SilentlyContinue
    if ($null -ne $command) {
        return $command.Source
    }
    return $null
}

function Find-Python {
    param([string]$Explicit)
    if (-not [string]::IsNullOrWhiteSpace($Explicit)) {
        return $Explicit
    }
    foreach ($candidate in @('py', 'python', 'python3')) {
        $command = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($null -ne $command) {
            if ($candidate -eq 'py') {
                return 'py -3'
            }
            return $command.Source
        }
    }
    return $null
}

function Invoke-External {
    param(
        [string]$Executable,
        [string[]]$Arguments,
        [string]$Description
    )
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = & $Executable @Arguments 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previous
    }
    if ($code -ne 0) {
        if ($null -ne $output) {
            foreach ($line in @($output)) {
                [Console]::Error.WriteLine("  " + [string]$line)
            }
        }
        throw "$Description failed (exit code $code)"
    }
}

try {
    $dirs = @()
    foreach ($item in $Path) {
        if (-not (Test-Path -LiteralPath $item -PathType Container)) {
            throw "Release directory not found: $item"
        }
        $dirs += (Resolve-Path -LiteralPath $item).Path
    }
    if ($dirs.Count -eq 0) {
        throw "At least one release directory is required."
    }

    $tool = $null
    if ($Generate) {
        $tool = Join-Path $PSScriptRoot 'formularly_release.py'
        if (-not (Test-Path -LiteralPath $tool)) {
            throw "formularly_release.py was not found next to this script: $tool"
        }
        $pythonExe = Find-Python -Explicit $Python
        if ($null -eq $pythonExe) {
            throw "Python 3 was not found; pass -Python <path> to generate checksum files."
        }
        foreach ($dir in $dirs) {
            if ($pythonExe -eq 'py -3') {
                Invoke-External -Executable 'py' -Arguments @('-3', $tool, 'checksums', $dir) -Description "checksums for $dir"
            } else {
                Invoke-External -Executable $pythonExe -Arguments @($tool, 'checksums', $dir) -Description "checksums for $dir"
            }
            Write-Host "[checksums] $dir"
        }
    }

    $useGpg = -not $NoGpg
    $useMinisign = (-not $NoMinisign) -and ((-not [string]::IsNullOrWhiteSpace($MinisignKey)) -or $Verify)
    if (-not $Verify -and -not $useGpg -and (-not $useMinisign -or [string]::IsNullOrWhiteSpace($MinisignKey))) {
        throw "No signing method available. Provide -GpgKey (or a default gpg key) or -MinisignKey."
    }

    $gpgExe = $null
    if ($useGpg) {
        $gpgExe = Resolve-Tool -Name $GpgPath
        if ($null -eq $gpgExe) {
            if (-not $Verify) {
                throw "gpg was not found; install GnuPG or pass -NoGpg."
            }
            $useGpg = $false
            Write-Warning "gpg was not found; skipping OpenPGP signature checks."
        }
    }
    $minisignExe = $null
    if ($useMinisign) {
        $minisignExe = Resolve-Tool -Name $MinisignPath
        if ($null -eq $minisignExe) {
            if (-not $Verify) {
                throw "minisign was not found; install minisign or pass -NoMinisign."
            }
            $useMinisign = $false
            Write-Warning "minisign was not found; skipping minisign signature checks."
        }
    }

    $processed = 0
    foreach ($dir in $dirs) {
        $checksumFiles = @()
        foreach ($name in @('SHA256SUMS', 'SHA512SUMS')) {
            $candidate = Join-Path $dir $name
            if (Test-Path -LiteralPath $candidate -PathType Leaf) {
                $checksumFiles += $candidate
            }
        }
        if ($checksumFiles.Count -eq 0) {
            throw "No SHA256SUMS or SHA512SUMS in $dir; run formularly_release.py checksums first or add -Generate."
        }
        foreach ($file in $checksumFiles) {
            $processed++
            if ($Verify) {
                $checked = 0
                $asc = "$file.asc"
                if (Test-Path -LiteralPath $asc -PathType Leaf) {
                    if (-not $useGpg) {
                        throw "gpg is required to verify $asc"
                    }
                    Invoke-External -Executable $gpgExe -Arguments @('--batch', '--verify', $asc, $file) -Description "OpenPGP verification of $file"
                    Write-Host "[verified] $asc"
                    $checked++
                }
                $mini = "$file.minisig"
                if (Test-Path -LiteralPath $mini -PathType Leaf) {
                    if (-not $useMinisign) {
                        throw "minisign is required to verify $mini"
                    }
                    if ([string]::IsNullOrWhiteSpace($MinisignPublicKey)) {
                        throw "The -MinisignPublicKey parameter is required to verify $mini"
                    }
                    Invoke-External -Executable $minisignExe -Arguments @('-V', '-m', $file, '-x', $mini, '-p', $MinisignPublicKey) -Description "minisign verification of $file"
                    Write-Host "[verified] $mini"
                    $checked++
                }
                if ($checked -eq 0) {
                    throw "No signature files found for $file"
                }
            } else {
                if ($useGpg) {
                    $arguments = @('--batch', '--yes', '--armor', '--detach-sign')
                    if (-not [string]::IsNullOrWhiteSpace($GpgKey)) {
                        $arguments += @('--local-user', $GpgKey)
                    }
                    $arguments += @('--output', "$file.asc", $file)
                    Invoke-External -Executable $gpgExe -Arguments $arguments -Description "OpenPGP signing of $file"
                    Write-Host "[signed] $file.asc"
                }
                if ($useMinisign) {
                    if ([string]::IsNullOrWhiteSpace($MinisignKey)) {
                        throw "The -MinisignKey parameter is required for minisign signing."
                    }
                    Invoke-External -Executable $minisignExe -Arguments @('-S', '-s', $MinisignKey, '-m', $file, '-x', "$file.minisig") -Description "minisign signing of $file"
                    Write-Host "[signed] $file.minisig"
                }
            }
        }
    }

    if ($Verify) {
        Write-Host "Verified $processed checksum file(s)."
    } else {
        Write-Host "Signed $processed checksum file(s)."
    }
    exit 0
} catch {
    [Console]::Error.WriteLine("error: " + $_.Exception.Message)
    exit 1
}
