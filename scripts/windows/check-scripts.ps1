#requires -Version 5.1
<#
.SYNOPSIS
Checks the repository's PowerShell scripts for Windows PowerShell 5.1 compatibility and safe patterns.

.DESCRIPTION
Parses every script under scripts/ with the PowerShell parser and reports:
- syntax errors;
- PowerShell 6/7 syntax, commands and parameters that Windows PowerShell 5.1 cannot run;
- .NET APIs that are missing from .NET Framework 4.8;
- PowerShell 6+ automatic variables;
- non-ASCII files without a UTF-8 byte-order mark;
- missing #requires -Version 5.1 headers;
- Write-Error inside catch blocks, which can hide the exit code and the message;
- unsafe removal commands and literal registry paths passed to provider cmdlets.

.PARAMETER Path
Files or folders to check. Defaults to the scripts folder of the checkout.

.PARAMETER Json
Print the report as JSON.

.EXAMPLE
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\windows\check-scripts.ps1

.EXAMPLE
pwsh -NoProfile -File scripts/windows/check-scripts.ps1 -Json
#>
[CmdletBinding()]
param(
    [string[]]$Path = @(),
    [switch]$Json
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$script:RepoRoot = [System.IO.Path]::GetFullPath((Split-Path -Parent (Split-Path -Parent $PSScriptRoot)))
$script:Problems = New-Object 'System.Collections.Generic.List[object]'
$script:InvokeExpressionCommand = 'invoke-' + 'expression'

$script:ForbiddenAutomaticVariables = @(
    'IsWindows',
    'IsLinux',
    'IsMacOS',
    'IsFreeBSD',
    'PSStyle',
    'PSNativeCommandUseErrorActionPreference',
    'EnabledExperimentalFeatures'
)

$script:ForbiddenCommands = @(
    'test-json',
    'get-error',
    'get-uptime',
    'remove-alias',
    'get-markdownoption',
    'set-markdownoption',
    'convertfrom-markdown',
    'show-markdown',
    'get-experimentalfeature',
    'enable-experimentalfeature',
    'disable-experimentalfeature',
    'get-psubsystem'
)

$script:CommandParameterRules = @{
    'convertfrom-json' = @('AsHashtable', 'Depth', 'NoEnumerate')
    'convertto-json' = @('AsArray', 'EscapeHandling')
    'join-path' = @('AdditionalChildPath')
    'foreach-object' = @('Parallel', 'ThrottleLimit')
    'start-process' = @('UseNewEnvironment')
    'get-childitem' = @('FollowSymlink')
    'invoke-webrequest' = @(
        'SkipCertificateCheck', 'SkipHttpErrorCheck', 'ResponseHeadersVariable', 'StatusCodeVariable',
        'HttpVersion', 'SslProtocol', 'AllowUnencryptedAuthentication', 'Authentication', 'Token',
        'MaximumRetryCount', 'RetryIntervalSec', 'Resume'
    )
    'invoke-restmethod' = @(
        'SkipCertificateCheck', 'SkipHttpErrorCheck', 'ResponseHeadersVariable', 'StatusCodeVariable',
        'HttpVersion', 'SslProtocol', 'AllowUnencryptedAuthentication', 'Authentication', 'Token',
        'MaximumRetryCount', 'RetryIntervalSec', 'Resume'
    )
    'get-content' = @('AsByteStream')
    'set-content' = @('AsByteStream')
    'add-content' = @('AsByteStream')
    'clear-content' = @('AsByteStream')
    'split-path' = @('LeafBase', 'Extension')
    'sort-object' = @('Stable', 'Top', 'Bottom')
    'set-itemproperty' = @('Type')
}

function Get-FormularlyDisplayPath {
    param([Parameter(Mandatory = $true)][string]$FullPath)
    $root = $script:RepoRoot.TrimEnd([char[]]@('\', '/'))
    $separator = [System.IO.Path]::DirectorySeparatorChar
    $prefix = $root + $separator
    if ($FullPath.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        return $FullPath.Substring($prefix.Length)
    }
    return $FullPath
}

function Add-FormularlyProblem {
    param(
        [Parameter(Mandatory = $true)][string]$File,
        [int]$Line = 1,
        [int]$Column = 1,
        [Parameter(Mandatory = $true)][string]$Rule,
        [Parameter(Mandatory = $true)][string]$Message
    )
    $script:Problems.Add([pscustomobject]@{
        file = (Get-FormularlyDisplayPath -FullPath $File)
        line = $Line
        column = $Column
        rule = $Rule
        message = $Message
    })
}

function Test-FormularlyParameterMatch {
    param([string]$Given, [string]$Full)
    if (-not $Given -or -not $Full) { return $false }
    if ($Given.Equals($Full, [System.StringComparison]::OrdinalIgnoreCase)) { return $true }
    if ($Given.Length -ge 2 -and $Full.StartsWith($Given, [System.StringComparison]::OrdinalIgnoreCase)) { return $true }
    return $false
}

function Get-FormularlyCommandName {
    param($CommandAst)
    $name = $CommandAst.GetCommandName()
    if ($null -eq $name) { return '' }
    $text = [string]$name
    $slash = $text.LastIndexOf('\')
    if ($slash -ge 0) { $text = $text.Substring($slash + 1) }
    $lower = $text.ToLowerInvariant()
    if ($lower -eq '%' -or $lower -eq 'foreach') { return 'foreach-object' }
    if ($lower -eq '?' -or $lower -eq 'where') { return 'where-object' }
    if ($lower -eq ('i' + 'ex')) { return $script:InvokeExpressionCommand }
    return $lower
}

function Get-FormularlyParameterValue {
    param($CommandAst, [int]$Index)
    $elements = @($CommandAst.CommandElements)
    $element = $elements[$Index]
    $argumentProperty = $element.PSObject.Properties['Argument']
    if ($null -ne $argumentProperty -and $null -ne $argumentProperty.Value) {
        return ([string]$argumentProperty.Value.Extent.Text).Trim([char[]]@("'", '"'))
    }
    if (($Index + 1) -lt $elements.Count) {
        $next = $elements[$Index + 1]
        if (-not ($next -is [System.Management.Automation.Language.CommandParameterAst])) {
            return ([string]$next.Extent.Text).Trim([char[]]@("'", '"'))
        }
    }
    return ''
}

function Get-FormularlyAstMemberName {
    param($MemberAst)
    if ($null -eq $MemberAst) { return '' }
    if ($MemberAst -is [System.Management.Automation.Language.StringConstantExpressionAst]) {
        return [string]$MemberAst.Value
    }
    return ([string]$MemberAst.Extent.Text).Trim([char[]]@("'", '"'))
}

function Get-FormularlyAstTypeName {
    param($ExpressionAst)
    if ($ExpressionAst -is [System.Management.Automation.Language.TypeExpressionAst]) {
        $name = [string]$ExpressionAst.TypeName.FullName
        if ($name) { return $name }
        return ([string]$ExpressionAst.Extent.Text).Trim([char[]]@('[', ']', ' ', "`t"))
    }
    return ''
}

function Test-FormularlyWriteErrorContinues {
    param($CommandAst)
    $elements = @($CommandAst.CommandElements)
    for ($index = 0; $index -lt $elements.Count; $index++) {
        $element = $elements[$index]
        if ($element -is [System.Management.Automation.Language.CommandParameterAst]) {
            $parameter = [string]$element.ParameterName
            if ($parameter -match '^(?i)ErrorAction$') {
                $value = ''
                $argumentProperty = $element.PSObject.Properties['Argument']
                if ($null -ne $argumentProperty -and $null -ne $argumentProperty.Value) {
                    $value = [string]$argumentProperty.Value.Extent.Text
                } elseif (($index + 1) -lt $elements.Count) {
                    $value = [string]$elements[$index + 1].Extent.Text
                }
                $value = $value.Trim([char[]]@("'", '"', ' ', "`t"))
                if ($value -match '^(?i)(Continue|SilentlyContinue|Ignore)$') { return $true }
            }
        }
    }
    return $false
}

function Test-FormularlyDeleteCommand {
    param($CommandAst, [string]$CommandName, [string]$File)
    $line = $CommandAst.Extent.StartLineNumber
    $column = $CommandAst.Extent.StartColumnNumber
    $hasLiteralPath = $false
    $hasPath = $false
    foreach ($element in $CommandAst.CommandElements) {
        if ($element -is [System.Management.Automation.Language.CommandParameterAst]) {
            $parameter = [string]$element.ParameterName
            if ($parameter -ieq 'LiteralPath') { $hasLiteralPath = $true }
            elseif ($parameter -ieq 'Path') { $hasPath = $true }
        }
    }
    if ($hasPath -and -not $hasLiteralPath) {
        Add-FormularlyProblem -File $File -Line $line -Column $column -Rule 'unsafe-remove' -Message ("use -LiteralPath instead of -Path for " + $CommandName)
    } elseif (-not $hasLiteralPath) {
        Add-FormularlyProblem -File $File -Line $line -Column $column -Rule 'unsafe-remove' -Message ("use -LiteralPath for " + $CommandName)
    }
    foreach ($element in $CommandAst.CommandElements) {
        if ($element -is [System.Management.Automation.Language.StringConstantExpressionAst]) {
            $value = ([string]$element.Value).Trim()
            if ($value -match '^([A-Za-z]:[\\/]?|[\\/])$') {
                Add-FormularlyProblem -File $File -Line $line -Column $column -Rule 'unsafe-remove' -Message ("refusing literal filesystem root '" + $value + "' in " + $CommandName)
            }
            if ($value.Contains('*') -or $value.Contains('?')) {
                Add-FormularlyProblem -File $File -Line $line -Column $column -Rule 'unsafe-remove' -Message ("wildcard path '" + $value + "' in " + $CommandName)
            }
        }
    }
}

function Test-FormularlyCommandAst {
    param($CommandAst, [string]$File)
    $name = Get-FormularlyCommandName -CommandAst $CommandAst
    if (-not $name) { return }
    $line = $CommandAst.Extent.StartLineNumber
    $column = $CommandAst.Extent.StartColumnNumber

    if ($name -eq $script:InvokeExpressionCommand -or $name -eq 'set-executionpolicy') {
        Add-FormularlyProblem -File $File -Line $line -Column $column -Rule 'unsafe-command' -Message ("'" + $name + "' is not allowed in these scripts")
    }
    if (@($script:ForbiddenCommands) -contains $name) {
        Add-FormularlyProblem -File $File -Line $line -Column $column -Rule 'command-5.1' -Message ("'" + $name + "' requires PowerShell 6 or newer")
    }

    $parameterNames = @()
    $elements = @($CommandAst.CommandElements)
    for ($index = 0; $index -lt $elements.Count; $index++) {
        $element = $elements[$index]
        if ($element -is [System.Management.Automation.Language.CommandParameterAst]) {
            $parameterName = [string]$element.ParameterName
            $parameterNames += $parameterName
            if ($name -eq 'start-process' -and $parameterName -ieq 'Verb') {
                $verb = Get-FormularlyParameterValue -CommandAst $CommandAst -Index $index
                if ($verb -ieq 'RunAs') {
                    Add-FormularlyProblem -File $File -Line $line -Column $column -Rule 'unsafe-command' -Message 'Start-Process -Verb RunAs is not allowed in these scripts'
                }
            }
            if (@('get-content', 'set-content', 'add-content', 'clear-content', 'out-file') -contains $name -and $parameterName -ieq 'Encoding') {
                $encoding = Get-FormularlyParameterValue -CommandAst $CommandAst -Index $index
                if ($encoding -match '^(?i)(utf8NoBOM|utf8BOM|ansi)$') {
                    Add-FormularlyProblem -File $File -Line $line -Column $column -Rule 'command-5.1' -Message ("Encoding value '" + $encoding + "' requires PowerShell 6 or newer")
                }
            }
        }
    }
    if ($script:CommandParameterRules.ContainsKey($name)) {
        foreach ($forbidden in @($script:CommandParameterRules[$name])) {
            foreach ($given in $parameterNames) {
                if (Test-FormularlyParameterMatch -Given $given -Full $forbidden) {
                    Add-FormularlyProblem -File $File -Line $line -Column $column -Rule 'command-5.1' -Message ("-" + $forbidden + " on " + $name + " is not available in Windows PowerShell 5.1")
                    break
                }
            }
        }
    }

    if (@('remove-item', 'remove-itemproperty', 'clear-item', 'clear-itemproperty') -contains $name) {
        Test-FormularlyDeleteCommand -CommandAst $CommandAst -CommandName $name -File $File
    }
    if (@('new-item', 'set-itemproperty', 'new-itemproperty', 'remove-item', 'remove-itemproperty', 'clear-itemproperty', 'set-item', 'remove-item') -contains $name) {
        foreach ($element in $CommandAst.CommandElements) {
            if ($element -is [System.Management.Automation.Language.StringConstantExpressionAst]) {
                $value = ([string]$element.Value).Trim()
                if ($value -match '^(?i)(HKLM|HKCU|HKCR|HKU|HKCC|Registry)(:|::|\\)') {
                    Add-FormularlyProblem -File $File -Line $line -Column $column -Rule 'unsafe-registry' -Message ("literal registry path '" + $value + "' passed to " + $name + "; use the validated Formularly helpers")
                }
            }
        }
    }
}

function Test-FormularlyCatchClause {
    param($CatchAst, [string]$File)
    $commands = $CatchAst.FindAll({ param($node) $node -is [System.Management.Automation.Language.CommandAst] }, $true)
    foreach ($command in $commands) {
        if ((Get-FormularlyCommandName -CommandAst $command) -eq 'write-error') {
            if (-not (Test-FormularlyWriteErrorContinues -CommandAst $command)) {
                Add-FormularlyProblem -File $File -Line $command.Extent.StartLineNumber -Column $command.Extent.StartColumnNumber -Rule 'catch-error' -Message 'Write-Error inside catch stops before exit 1; use [Console]::Error.WriteLine or -ErrorAction Continue'
            }
        }
    }
}

function Test-FormularlyMemberExpression {
    param($MemberAst, [string]$File)
    $isInvoke = $MemberAst -is [System.Management.Automation.Language.InvokeMemberExpressionAst]
    $isProperty = $MemberAst -is [System.Management.Automation.Language.MemberExpressionAst]
    if (-not $isInvoke -and -not $isProperty) { return }
    $expression = $MemberAst.Expression
    $typeName = Get-FormularlyAstTypeName -ExpressionAst $expression
    $memberName = Get-FormularlyAstMemberName -MemberAst $MemberAst.Member
    if (-not $memberName) { return }
    $lowerType = $typeName.ToLowerInvariant()
    $lowerMember = $memberName.ToLowerInvariant()
    $argumentCount = 0
    if ($isInvoke) { $argumentCount = @($MemberAst.Arguments).Count }

    $message = ''
    if (-not $typeName) {
        if ($lowerMember -eq 'argumentlist') {
            $message = 'ProcessStartInfo.ArgumentList is missing from .NET Framework 4.8'
        } elseif ($lowerMember -eq 'getrelativepath' -or $lowerMember -eq 'trimendingdirectoryseparator' -or $lowerMember -eq 'endsindirectoryseparator') {
            $message = 'System.IO.Path.' + $memberName + ' is missing from .NET Framework 4.8'
        } elseif ($lowerMember -eq 'processpath') {
            $message = 'System.Environment.ProcessPath is missing from .NET Framework 4.8'
        } elseif ($lowerMember -eq 'tohexstring' -or $lowerMember -eq 'fromhexstring') {
            $message = 'System.Convert.' + $memberName + ' is missing from .NET Framework 4.8'
        } elseif ($lowerMember -match '^(readall|writeall|appendall).*async$') {
            $message = 'Async file method ' + $memberName + ' is missing from .NET Framework 4.8'
        }
    } elseif ($lowerType -eq 'system.io.path') {
        if (@('getrelativepath', 'join', 'trimendingdirectoryseparator', 'endsindirectoryseparator') -contains $lowerMember) {
            $message = 'System.IO.Path.' + $memberName + ' is missing from .NET Framework 4.8'
        }
    } elseif ($lowerType -eq 'system.environment') {
        if ($lowerMember -eq 'processpath') { $message = 'System.Environment.ProcessPath is missing from .NET Framework 4.8' }
    } elseif ($lowerType -eq 'system.operatingsystem') {
        if ($lowerMember.StartsWith('is')) { $message = 'System.OperatingSystem.' + $memberName + ' is missing from .NET Framework 4.8' }
    } elseif ($lowerType -eq 'system.io.file') {
        if ($lowerMember -match '^(readall|writeall|appendall).*async$' -or ($lowerMember -eq 'move' -and $argumentCount -gt 2)) {
            $message = 'System.IO.File.' + $memberName + ' overload is missing from .NET Framework 4.8'
        }
    } elseif ($lowerType -eq 'system.convert') {
        if (@('tohexstring', 'fromhexstring', 'trytohexstring') -contains $lowerMember) {
            $message = 'System.Convert.' + $memberName + ' is missing from .NET Framework 4.8'
        }
    } elseif ($lowerType.StartsWith('system.security.cryptography.')) {
        if (@('hashdata', 'tryhashdata') -contains $lowerMember) {
            $message = 'static HashData is missing from .NET Framework 4.8'
        }
    } elseif ($lowerType -eq 'system.math') {
        if ($lowerMember -eq 'clamp') { $message = 'System.Math.Clamp is missing from .NET Framework 4.8' }
    } elseif ($lowerType -eq 'system.random') {
        if ($lowerMember -eq 'shared') { $message = 'System.Random.Shared is missing from .NET Framework 4.8' }
    } elseif ($lowerType -eq 'system.array') {
        if ($lowerMember -eq 'fill') { $message = 'System.Array.Fill is missing from .NET Framework 4.8' }
    } elseif ($lowerType -eq 'system.string') {
        if ($lowerMember -eq 'contains' -and $argumentCount -ge 2) { $message = 'String.Contains(string, StringComparison) is missing from .NET Framework 4.8' }
    } elseif ($lowerType -eq 'system.diagnostics.processstartinfo') {
        if ($lowerMember -eq 'argumentlist') { $message = 'ProcessStartInfo.ArgumentList is missing from .NET Framework 4.8' }
    } elseif ($lowerType -eq 'system.diagnostics.process') {
        if ($lowerMember -eq 'kill' -and $argumentCount -ge 1) { $message = 'Process.Kill(bool) is missing from .NET Framework 4.8' }
    }
    if ($message) {
        Add-FormularlyProblem -File $File -Line $MemberAst.Extent.StartLineNumber -Column $MemberAst.Extent.StartColumnNumber -Rule 'dotnet-api' -Message $message
    }
}

function Get-FormularlySyntaxParseRule {
    param($ParseError, [string[]]$Lines)
    $message = [string]$ParseError.Message
    $lineText = ''
    try {
        $lineNumber = [int]$ParseError.Extent.StartLineNumber
        if ($lineNumber -ge 1 -and $lineNumber -le $Lines.Count) {
            $lineText = [string]$Lines[$lineNumber - 1]
        }
    } catch {
        $lineText = ''
    }
    # Windows PowerShell 5.1 reports PowerShell 7 syntax as a generic parse
    # error, while PowerShell 7 parses it and reports syntax-5.1 from tokens
    # and nodes. Classify those parser errors as syntax-5.1 on every version
    # so the rules are the same on Windows PowerShell 5.1, PowerShell 7 and
    # Linux.
    $powershell7 = $false
    if ($message -match '(?i)unexpected token\s+[''"]?(\?\?=?|\?|&&|\|\|)[''"]?') { $powershell7 = $true }
    if ($message -match '(?i)the token\s+[''"]?(\?\?=?|&&|\|\|)[''"]?') { $powershell7 = $true }
    if ($lineText -match '\?\?') { $powershell7 = $true }
    if ($lineText -match '\?(?!\?)[^?\r\n]+:') { $powershell7 = $true }
    if ($lineText -match '&&|\|\|') { $powershell7 = $true }
    if ($powershell7) {
        return @{
            Rule = 'syntax-5.1'
            Message = ($message + ' (PowerShell 7 syntax is not available in Windows PowerShell 5.1)')
        }
    }
    return @{ Rule = 'parse'; Message = $message }
}

function Test-FormularlyScriptFile {
    param([Parameter(Mandatory = $true)][string]$File)
    $bytes = [System.IO.File]::ReadAllBytes($File)
    $hasUtf8Bom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
    if (-not $hasUtf8Bom) {
        $nonAscii = $false
        foreach ($byte in $bytes) {
            if ($byte -gt 127) { $nonAscii = $true; break }
        }
        if ($nonAscii) {
            Add-FormularlyProblem -File $File -Line 1 -Column 1 -Rule 'encoding' -Message 'non-ASCII text needs a UTF-8 byte-order mark for Windows PowerShell 5.1'
        }
    }
    $text = [System.IO.File]::ReadAllText($File)
    if ($text -notmatch '(?im)^\s*#requires\s+-Version\s+5\.1(?:\s|$)') {
        Add-FormularlyProblem -File $File -Line 1 -Column 1 -Rule 'requires' -Message 'add a "#requires -Version 5.1" line'
    }

    $tokens = $null
    $parseErrors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($File, [ref]$tokens, [ref]$parseErrors)
    $sourceLines = @($text -split "\r?\n")
    foreach ($parseError in @($parseErrors)) {
        $classification = Get-FormularlySyntaxParseRule -ParseError $parseError -Lines $sourceLines
        Add-FormularlyProblem -File $File -Line $parseError.Extent.StartLineNumber -Column $parseError.Extent.StartColumnNumber -Rule $classification.Rule -Message $classification.Message
    }
    if ($null -ne $tokens) {
        foreach ($token in $tokens) {
            $kind = $token.Kind.ToString()
            if (@('QuestionQuestion', 'QuestionQuestionEquals', 'AndAnd', 'OrOr') -contains $kind) {
                Add-FormularlyProblem -File $File -Line $token.Extent.StartLineNumber -Column $token.Extent.StartColumnNumber -Rule 'syntax-5.1' -Message ("'" + $token.Text + "' requires PowerShell 7")
            }
        }
    }
    if ($null -eq $ast) { return }

    foreach ($node in @($ast.FindAll({ param($item) $true }, $true))) {
        $nodeType = $node.GetType().Name
        if ($nodeType -eq 'TernaryExpressionAst' -or $nodeType -eq 'PipelineChainAst') {
            Add-FormularlyProblem -File $File -Line $node.Extent.StartLineNumber -Column $node.Extent.StartColumnNumber -Rule 'syntax-5.1' -Message ($nodeType + ' requires PowerShell 7')
        } elseif ($node -is [System.Management.Automation.Language.NamedBlockAst]) {
            if ([string]$node.BlockKind -eq 'Clean') {
                Add-FormularlyProblem -File $File -Line $node.Extent.StartLineNumber -Column $node.Extent.StartColumnNumber -Rule 'syntax-5.1' -Message 'clean block requires PowerShell 7'
            }
        } elseif ($node -is [System.Management.Automation.Language.VariableExpressionAst]) {
            $variableName = [string]$node.VariablePath.UserPath
            if (@($script:ForbiddenAutomaticVariables) -contains $variableName) {
                Add-FormularlyProblem -File $File -Line $node.Extent.StartLineNumber -Column $node.Extent.StartColumnNumber -Rule 'automatic-variable' -Message ('$' + $variableName + ' is not available in Windows PowerShell 5.1')
            }
        } elseif ($node -is [System.Management.Automation.Language.CommandAst]) {
            Test-FormularlyCommandAst -CommandAst $node -File $File
        } elseif ($node -is [System.Management.Automation.Language.CatchClauseAst]) {
            Test-FormularlyCatchClause -CatchAst $node -File $File
        } elseif ($node -is [System.Management.Automation.Language.InvokeMemberExpressionAst] -or $node -is [System.Management.Automation.Language.MemberExpressionAst]) {
            Test-FormularlyMemberExpression -MemberAst $node -File $File
        } elseif ($node -is [System.Management.Automation.Language.TypeExpressionAst]) {
            $typeName = [string]$node.TypeName.FullName
            $lowerType = $typeName.ToLowerInvariant()
            if ($lowerType -eq 'system.text.json' -or $lowerType.StartsWith('system.text.json.') -or
                @('system.half', 'system.index', 'system.range', 'system.numerics.bitoperations') -contains $lowerType -or
                $lowerType -eq 'system.threading.channels' -or $lowerType.StartsWith('system.threading.channels.')) {
                Add-FormularlyProblem -File $File -Line $node.Extent.StartLineNumber -Column $node.Extent.StartColumnNumber -Rule 'dotnet-api' -Message ($typeName + ' is missing from .NET Framework 4.8')
            }
        }
    }

}

$files = New-Object 'System.Collections.Generic.List[string]'
if ($Path -and $Path.Count -gt 0) {
    foreach ($item in $Path) {
        if (-not (Test-Path -LiteralPath $item)) { throw ('Path not found: ' + $item) }
        $resolved = (Resolve-Path -LiteralPath $item).Path
        if (Test-Path -LiteralPath $resolved -PathType Container) {
            foreach ($child in @(Get-ChildItem -LiteralPath $resolved -Filter '*.ps1' -File -Recurse)) {
                $files.Add($child.FullName)
            }
        } else {
            $files.Add($resolved)
        }
    }
} else {
    $scriptsRoot = Join-Path $script:RepoRoot 'scripts'
    if (-not (Test-Path -LiteralPath $scriptsRoot -PathType Container)) { throw ('Scripts folder not found: ' + $scriptsRoot) }
    foreach ($child in @(Get-ChildItem -LiteralPath $scriptsRoot -Filter '*.ps1' -File -Recurse)) {
        $files.Add($child.FullName)
    }
}
$sortedFiles = @($files.ToArray() | Sort-Object -Unique)
foreach ($file in $sortedFiles) {
    Test-FormularlyScriptFile -File $file
}
$problemArray = @($script:Problems.ToArray())
if ($Json) {
    $displayFiles = @()
    foreach ($file in $sortedFiles) { $displayFiles += @(Get-FormularlyDisplayPath -FullPath $file) }
    $report = [ordered]@{
        ok = ($problemArray.Count -eq 0)
        filesChecked = $sortedFiles.Count
        files = $displayFiles
        problems = $problemArray
    }
    Write-Output ($report | ConvertTo-Json -Depth 6)
} else {
    foreach ($problem in $problemArray) {
        Write-Output ("{0}:{1}:{2}: {3} [{4}]" -f $problem.file, $problem.line, $problem.column, $problem.message, $problem.rule)
    }
    Write-Output ("checked {0} PowerShell script(s); {1} problem(s)" -f $sortedFiles.Count, $problemArray.Count)
}
if ($problemArray.Count -gt 0) { exit 1 }
exit 0
