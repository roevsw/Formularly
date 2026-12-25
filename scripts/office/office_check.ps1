#Requires -Version 5.1
<#
.SYNOPSIS
Run the Formularly Office add-in readiness check with the first Python 3.10 or newer found.

.DESCRIPTION
Finds Python through the Windows "py" launcher or the python/python3 commands,
then runs scripts\office\office_doctor.py with the same checkout and forwards
the exit code. Extra arguments are passed through to office_doctor.py.

.PARAMETER Https
Start the local server with HTTPS for the checks.

.PARAMETER Json
Print the JSON report instead of text.

.PARAMETER SkipServer
Skip starting or probing the local server.

.PARAMETER SkipProtocol
Skip formularly:// and .eqe registration checks.

.PARAMETER Strict
Treat warnings as failures.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\office\office_check.ps1

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\office\office_check.ps1 -Https -Strict

.EXAMPLE
powershell -ExecutionPolicy Bypass -File scripts\office\office_check.ps1 -Json > readiness.json
#>
[CmdletBinding()]
param(
    [switch]$Https,
    [switch]$Json,
    [switch]$SkipServer,
    [switch]$SkipProtocol,
    [switch]$Strict,

    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Extra
)

$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$doctor = Join-Path $PSScriptRoot 'office_doctor.py'
if (-not (Test-Path -LiteralPath $doctor -PathType Leaf)) {
    [Console]::Error.WriteLine("office_doctor.py was not found next to this script: $doctor")
    exit 1
}

function Find-PythonCommand {
    $candidates = @()
    foreach ($launcher in @('py.exe', 'py')) {
        $py = Get-Command $launcher -ErrorAction SilentlyContinue
        if ($null -ne $py) {
            $candidates += , @($py.Source, '-3')
        }
    }
    foreach ($name in @('python.exe', 'python', 'python3.exe', 'python3')) {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        if ($null -ne $cmd) {
            $candidates += , @($cmd.Source)
        }
    }
    foreach ($candidate in $candidates) {
        $exe = $candidate[0]
        $prefix = @()
        if ($candidate.Length -gt 1) {
            $prefix = $candidate[1..($candidate.Length - 1)]
        }
        $probe = @($prefix) + @('-c', 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)')
        try {
            & $exe @probe 2>$null | Out-Null
            if ($LASTEXITCODE -eq 0) {
                return , (@($exe) + $prefix)
            }
        }
        catch {
            continue
        }
    }
    return $null
}

$python = Find-PythonCommand
if ($null -eq $python) {
    [Console]::Error.WriteLine('Python 3.10 or newer was not found. Install it from https://www.python.org/downloads/ and run this script again.')
    exit 1
}

$exe = $python[0]
$prefix = @()
if ($python.Length -gt 1) {
    $prefix = $python[1..($python.Length - 1)]
}

$arguments = @($prefix) + @($doctor, '--repo', $repoRoot)
if ($Https) { $arguments += '--https' }
if ($Json) { $arguments += '--json' }
if ($SkipServer) { $arguments += '--skip-server' }
if ($SkipProtocol) { $arguments += '--skip-protocol' }
if ($Strict) { $arguments += '--strict' }
if ($null -ne $Extra) { $arguments += $Extra }

& $exe @arguments
$code = $LASTEXITCODE
if ($null -eq $code) {
    $code = 0
}
exit $code
