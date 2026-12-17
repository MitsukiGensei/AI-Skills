#requires -Version 5.1
<#
.SYNOPSIS
    Runs one CLI turn (codex / agy / claude) inside a VISIBLE terminal window,
    streaming live readable progress to the console while mirroring raw output
    into log files.

.DESCRIPTION
    Launched by engine-agent.ps1 (or legacy codex-window-runner.ps1 shims) in a
    new Windows Terminal tab (or plain PowerShell window). Uses ProcessStartInfo
    with proper Win32 command-line escaping so complex arguments (such as inline
    JSON schemas for claude --json-schema) pass through intact. Pure ASCII.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Exe,
    [string]$ArgsB64 = '',
    [string]$ArgsFile = '',
    [Parameter(Mandatory = $true)][string]$PromptFile,
    [Parameter(Mandatory = $true)][string]$WorkDir,
    [Parameter(Mandatory = $true)][string]$StdoutFile,
    [Parameter(Mandatory = $true)][string]$StderrFile,
    [Parameter(Mandatory = $true)][string]$DoneFile,
    [Parameter(Mandatory = $true)][string]$PidFile,
    [string]$Title = 'Engine',
    [ValidateSet('raw', 'agy-ndjson', 'claude-ndjson')][string]$StreamFormat = 'raw',
    [switch]$NoStdin
)

$ErrorActionPreference = 'Continue'
try { $host.UI.RawUI.WindowTitle = $Title } catch { }

# The pid file is also the launch lock. engine-agent.ps1 starts a second
# runner when its first launch path is slow to show up, so only the runner
# that manages to create this file may run the CLI.
try {
    $pidStream = [System.IO.File]::Open($PidFile, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::Read)
    $pidBytes = [System.Text.Encoding]::ASCII.GetBytes("$PID")
    $pidStream.Write($pidBytes, 0, $pidBytes.Length)
    $pidStream.Close()
} catch [System.IO.IOException] {
    Write-Host '[runner] another runner already owns this packet; exiting.' -ForegroundColor Yellow
    Start-Sleep -Seconds 2
    exit 0
}

$OutputEncoding = New-Object System.Text.UTF8Encoding $false
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

function ConvertTo-Win32Arg {
    param([string]$Arg)
    if ($null -eq $Arg -or $Arg.Length -eq 0) { return '""' }
    if ($Arg -notmatch '[\s"]') { return $Arg }
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.Append('"')
    $bs = 0
    for ($i = 0; $i -lt $Arg.Length; $i++) {
        $ch = $Arg[$i]
        if ($ch -eq '\') {
            $bs++
        } elseif ($ch -eq '"') {
            [void]$sb.Append(('\' * ($bs * 2 + 1)) + '"')
            $bs = 0
        } else {
            if ($bs -gt 0) {
                [void]$sb.Append('\' * $bs)
                $bs = 0
            }
            [void]$sb.Append($ch)
        }
    }
    if ($bs -gt 0) { [void]$sb.Append('\' * ($bs * 2)) }
    [void]$sb.Append('"')
    return $sb.ToString()
}

function Format-StreamLine {
    param([string]$Line, [string]$Format, [ref]$InTextLine)

    if ($Format -eq 'raw') {
        Write-Host $Line
        return
    }

    $trimmed = $Line.Trim()
    if (-not $trimmed.StartsWith('{')) {
        if ($InTextLine.Value) { Write-Host ''; $InTextLine.Value = $false }
        Write-Host $Line
        return
    }

    $obj = $null
    try { $obj = $trimmed | ConvertFrom-Json } catch {
        if ($InTextLine.Value) { Write-Host ''; $InTextLine.Value = $false }
        Write-Host $Line
        return
    }

    if ($Format -eq 'agy-ndjson') {
        switch ($obj.event) {
            'init' {
                if ($InTextLine.Value) { Write-Host ''; $InTextLine.Value = $false }
                Write-Host ("[agy] model=$($obj.init.model) cwd=$($obj.init.cwd)") -ForegroundColor Cyan
            }
            'step_update' {
                $su = $obj.step_update
                if ($su.text_delta) {
                    Write-Host -NoNewline $su.text_delta
                    $InTextLine.Value = $true
                } elseif ($su.step_type -and $su.step_type -ne 'agent_response') {
                    if ($InTextLine.Value) { Write-Host ''; $InTextLine.Value = $false }
                    $tool = $(if ($su.tool_name) { " tool=$($su.tool_name)" } else { '' })
                    Write-Host ("[agy:$($su.step_index)] $($su.step_type) $($su.state)$tool") -ForegroundColor DarkGray
                }
            }
            'result' {
                if ($InTextLine.Value) { Write-Host ''; $InTextLine.Value = $false }
                $r = $obj.result
                $tok = $(if ($r.usage) { " tokens=$($r.usage.total_tokens)" } else { '' })
                Write-Host ("[agy] status=$($r.status) duration=$([math]::Round($r.duration_seconds,1))s turns=$($r.num_turns)$tok") -ForegroundColor Green
            }
        }
        return
    }

    if ($Format -eq 'claude-ndjson') {
        switch ($obj.type) {
            'system' {
                if ($obj.subtype -eq 'init') {
                    if ($InTextLine.Value) { Write-Host ''; $InTextLine.Value = $false }
                    Write-Host ("[claude] session=$($obj.session_id) cwd=$($obj.cwd)") -ForegroundColor Cyan
                }
            }
            'stream_event' {
                $ev = $obj.event
                if ($ev -and $ev.type -eq 'content_block_delta' -and $ev.delta) {
                    if ($ev.delta.text) {
                        Write-Host -NoNewline $ev.delta.text
                        $InTextLine.Value = $true
                    } elseif ($ev.delta.thinking) {
                        Write-Host -NoNewline $ev.delta.thinking -ForegroundColor DarkGray
                        $InTextLine.Value = $true
                    }
                }
            }
            'assistant' {
                if ($obj.message -and $obj.message.content) {
                    foreach ($blk in $obj.message.content) {
                        if ($blk.type -eq 'tool_use') {
                            if ($InTextLine.Value) { Write-Host ''; $InTextLine.Value = $false }
                            Write-Host ("[claude:tool] $($blk.name)") -ForegroundColor Yellow
                        }
                    }
                }
            }
            'result' {
                if ($InTextLine.Value) { Write-Host ''; $InTextLine.Value = $false }
                $cost = $(if ($null -ne $obj.total_cost_usd) { " cost=`$$([math]::Round([double]$obj.total_cost_usd,4))" } else { '' })
                Write-Host ("[claude] subtype=$($obj.subtype) is_error=$($obj.is_error) duration=$($obj.duration_ms)ms turns=$($obj.num_turns)$cost") -ForegroundColor Green
            }
        }
        return
    }
}

$cliArgs = @()
try {
    if ($ArgsFile) {
        $rawJson = [System.IO.File]::ReadAllText($ArgsFile, [System.Text.Encoding]::UTF8)
        $parsedArgs = ConvertFrom-Json $rawJson
        $cliArgs = @($parsedArgs | ForEach-Object { [string]$_ })
    } elseif ($ArgsB64) {
        $decoded = [System.Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($ArgsB64))
        $parsedArgs = ConvertFrom-Json $decoded
        $cliArgs = @($parsedArgs | ForEach-Object { [string]$_ })
    } else {
        throw 'Either -ArgsFile or -ArgsB64 is required'
    }
} catch {
    Set-Content -LiteralPath $DoneFile -Value -1
    Write-Host "[runner] failed to decode args: $($_.Exception.Message)" -ForegroundColor Red
    Read-Host | Out-Null
    exit 1
}

$enc = New-Object System.Text.UTF8Encoding $false
$outW = New-Object System.IO.StreamWriter($StdoutFile, $false, $enc)
$errW = New-Object System.IO.StreamWriter($StderrFile, $false, $enc)
$outW.AutoFlush = $true
$errW.AutoFlush = $true

$exitCode = -1
$proc = $null
try {
    $argLine = ($cliArgs | ForEach-Object { ConvertTo-Win32Arg $_ }) -join ' '
    Write-Host ('[runner] ' + $Exe) -ForegroundColor Cyan
    Write-Host ('[runner] cwd: ' + $WorkDir) -ForegroundColor Cyan
    Write-Host ('[runner] stream: ' + $StreamFormat) -ForegroundColor Cyan
    Write-Host ''

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Exe
    $psi.Arguments = $argLine
    $psi.WorkingDirectory = $WorkDir
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardInput = (-not $NoStdin.IsPresent)
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    if ($Exe -match 'claude\.exe$') {
        $null = $psi.EnvironmentVariables.Remove('CLAUDECODE')
    }

    $proc = [System.Diagnostics.Process]::Start($psi)

    if (-not $NoStdin) {
        $promptBytes = [System.IO.File]::ReadAllBytes($PromptFile)
        $writeTask = $proc.StandardInput.BaseStream.WriteAsync($promptBytes, 0, $promptBytes.Length)
        $writeTask.GetAwaiter().GetResult()
        $proc.StandardInput.Close()
    }

    # Async drain stderr prevents pipe buffer deadlock while stdout streams live.
    $errTask = $proc.StandardError.ReadToEndAsync()

    $inText = $false
    while ($null -ne ($line = $proc.StandardOutput.ReadLine())) {
        $outW.WriteLine($line)
        Format-StreamLine -Line $line -Format $StreamFormat -InTextLine ([ref]$inText)
    }
    if ($inText) { Write-Host '' }

    $proc.WaitForExit()
    $exitCode = $proc.ExitCode

    $errText = $errTask.GetAwaiter().GetResult()
    if ($errText) {
        foreach ($el in ($errText -split "`r?`n")) {
            if ($el -eq '') { continue }
            $errW.WriteLine($el)
            Write-Host $el -ForegroundColor DarkYellow
        }
    }
} catch {
    $errW.WriteLine('[runner] fatal: ' + $_.Exception.Message)
    Write-Host ('[runner] fatal: ' + $_.Exception.Message) -ForegroundColor Red
    $exitCode = -1
} finally {
    if ($proc) { $proc.Dispose() }
    $outW.Close()
    $errW.Close()
    Set-Content -LiteralPath $DoneFile -Value $exitCode
}

Write-Host ''
if ($exitCode -eq 0) {
    Write-Host '[runner] finished (exit 0); window closes in 5s...' -ForegroundColor Green
    Start-Sleep -Seconds 5
} else {
    Write-Host ('[runner] exited with ' + $exitCode + ' - window kept open; press Enter to close.') -ForegroundColor Red
    Read-Host | Out-Null
}
exit $exitCode
