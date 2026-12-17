#requires -Version 5.1
<#
.SYNOPSIS
    Unified non-interactive single-turn runner for codex, agy (Antigravity/Gemini), and claude.

.DESCRIPTION
    Shared by cross-review and orchestrator skills. Resolves the newest CLI binary
    and appropriate model for the chosen engine, injects read-only or write
    contracts into the prompt (UTF-8 no BOM), launches in a VISIBLE Windows
    Terminal tab by default (or headless with -Hidden), extracts structured/text
    output to -OutFile, and prints ONE compact JSON status line on stdout.

    Pure ASCII so Windows PowerShell 5.1 never mangles source literals.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][ValidateSet('codex', 'agy', 'claude')][string]$Engine,
    [Parameter(Mandatory = $true)][string]$PromptFile,
    [Parameter(Mandatory = $true)][string]$OutFile,
    [Parameter(Mandatory = $true)][string]$RepoRoot,

    [string]$SchemaFile = '',
    [ValidateSet('low', 'medium', 'high', 'xhigh', 'max', 'ultra')][string]$Effort = 'high',
    [string]$Model = 'auto',
    [ValidateSet('trivial', 'low', 'medium', 'high')][string]$Difficulty = 'high',
    [ValidateSet('auto', 'neon', 'carbon', 'hydrogen')][string]$Tier = 'auto',
    [int]$TimeoutSec = 2700,
    [switch]$NoFast,
    [switch]$NoThinking,
    [switch]$Hidden,
    [switch]$AllowWrite,
    [ValidateSet('auto', 'sandbox-ro', 'prompt-ro', 'write')][string]$Access = 'auto',
    [switch]$ApproveForMe,
    [string]$WorkDir = '',
    [string[]]$AddDirs = @(),
    [string]$ResumeId = '',
    [switch]$NoContract,
    [switch]$KeepHooks,
    [string]$Label = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Off

$Utf8NoBom = New-Object System.Text.UTF8Encoding $false

function Write-Status {
    param([hashtable]$Data, [int]$ExitCode)
    ($Data | ConvertTo-Json -Depth 8 -Compress)
    exit $ExitCode
}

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

function Get-Contract {
    param([string]$Name)
    $file = Join-Path $PSScriptRoot "contracts\$Name.md"
    if (Test-Path $file) {
        return ([System.IO.File]::ReadAllText($file, [System.Text.Encoding]::UTF8)).TrimEnd() + "`r`n`r`n"
    }
    if ($Name -eq 'write') {
        return @'
<<WRITE CONTRACT - highest priority, overrides anything below>>
Sandbox and approvals are OFF, so the boundary is this contract:
- Only files listed under this packet's EXCLUSIVE FILE LIST may be created,
  modified or deleted. Anything else is forbidden, including "while I am here"
  fixes to neighbouring problems - report those instead of touching them.
- No p4 submit, no git commit/push, no dependency installs, no global config.
- Your report must list every file path you actually changed; the caller
  diffs it, and any file outside the list sends the whole packet back.
<<END CONTRACT>>

'@
    }
    return @'
<<READ-ONLY CONTRACT - highest priority, overrides anything below>>
The sandbox is open, but your grant is READ-ONLY:
- Do not create, modify, delete or move any file. No p4 edit/add/revert/submit,
  no git add/commit/checkout/clean/push, no installs, no config changes.
- Allowed: reading files, grep/search, side-effect-free analysis commands.
- Your only artifact is the final reply itself.
- If the task seems to ask you to edit files, do not: say in the reply that the
  packet was not granted write access.
<<END CONTRACT>>

'@
}

# --- Preflight --------------------------------------------------------------
if (-not (Test-Path $PromptFile)) {
    Write-Status @{ ok = $false; engine = $Engine; error = "PromptFile not found: $PromptFile" } 2
}
if (-not (Test-Path $RepoRoot)) {
    Write-Status @{ ok = $false; engine = $Engine; error = "RepoRoot not found: $RepoRoot" } 2
}
if ($SchemaFile) {
    if (-not (Test-Path $SchemaFile)) {
        Write-Status @{ ok = $false; engine = $Engine; error = "SchemaFile not found: $SchemaFile" } 2
    }
    $schemaBytes = [System.IO.File]::ReadAllBytes($SchemaFile)
    if ($schemaBytes.Length -ge 3 -and $schemaBytes[0] -eq 0xEF -and $schemaBytes[1] -eq 0xBB -and $schemaBytes[2] -eq 0xBF) {
        [System.IO.File]::WriteAllBytes($SchemaFile, $schemaBytes[3..($schemaBytes.Length - 1)])
    }
}

$PromptFile = (Resolve-Path -LiteralPath $PromptFile).Path
$RepoRoot = (Resolve-Path -LiteralPath $RepoRoot).Path
if ($SchemaFile) { $SchemaFile = (Resolve-Path -LiteralPath $SchemaFile).Path }
if (-not $WorkDir) { $WorkDir = Split-Path -Parent $PromptFile }
if (Test-Path $WorkDir) { $WorkDir = (Resolve-Path -LiteralPath $WorkDir).Path }
if (-not [System.IO.Path]::IsPathRooted($OutFile)) { $OutFile = Join-Path (Get-Location).Path $OutFile }

$outDir = Split-Path -Parent $OutFile
if ($outDir -and -not (Test-Path $outDir)) { New-Item -ItemType Directory -Force -Path $outDir | Out-Null }
if (Test-Path $OutFile) { Remove-Item $OutFile -Force }

$stdoutFile = "$OutFile.stdout.log"
$stderrFile = "$OutFile.stderr.log"

# -AddDirs loses its array binding when this script is started through
# `powershell -File` (agent-fleet.ps1 does that), so callers may pass one
# '|'-joined string instead. Split it here and report entries that do not
# exist rather than dropping them silently.
$addDirList = @()
$addDirMissing = @()
foreach ($rawDir in $AddDirs) {
    foreach ($d in ([string]$rawDir -split '\|')) {
        $d = $d.Trim().Trim('"')
        if (-not $d) { continue }
        if (Test-Path -LiteralPath $d) { $addDirList += (Resolve-Path -LiteralPath $d).Path }
        else { $addDirMissing += $d }
    }
}

# --- Load model resolvers ---------------------------------------------------
foreach ($lib in @('codex-model.ps1', 'agy-model.ps1', 'claude-model.ps1')) {
    $p = Join-Path $PSScriptRoot $lib
    if (-not (Test-Path $p)) {
        Write-Status @{ ok = $false; engine = $Engine; error = "$lib not found in $PSScriptRoot" } 3
    }
    . $p
}

# --- Resolve CLI binary, model, access --------------------------------------
$cliExe = $null
$cliVer = $null
$useModel = $null
$modelSource = $null
$modelNote = $null
$useTier = $null
$useEffort = $Effort
$useAccess = $Access

if ($useAccess -eq 'auto') {
    if ($AllowWrite) { $useAccess = 'write' }
    else { $useAccess = 'prompt-ro' }
} elseif ($AllowWrite -and $useAccess -ne 'write') {
    Write-Status @{ ok = $false; engine = $Engine; error = "-AllowWrite conflicts with -Access $useAccess" } 2
}

$argList = @()
$streamFormat = 'raw'
$runWorkDir = $RepoRoot

switch ($Engine) {
    'codex' {
        $resolved = Resolve-CodexExe
        if (-not $resolved.Path) {
            Write-Status @{ ok = $false; engine = 'codex'; error = 'codex.exe not found' } 3
        }
        $cliExe = $resolved.Path
        $cliVer = "$($resolved.Version)"

        $roBroken = ($resolved.Version -and $resolved.Version -ge [version]'0.150.0')
        if ($Access -eq 'auto' -and -not $AllowWrite) {
            $useAccess = $(if ($roBroken) { 'prompt-ro' } else { 'sandbox-ro' })
        }
        if ($useAccess -eq 'sandbox-ro' -and $roBroken -and -not $ApproveForMe) {
            Write-Status @{
                ok     = $false
                engine = 'codex'
                error  = "codex $($resolved.Version): read-only sandbox blocks child processes; use -Access prompt-ro or -ApproveForMe"
            } 7
        }

        $catalog = Get-CodexCatalog -Exe $cliExe
        $pick = Resolve-CodexModel -Requested $Model -Catalog $catalog -Difficulty $Difficulty
        $useModel = $pick.Model
        $modelSource = $pick.Source
        $modelNote = $pick.Note
        $useEffort = Resolve-CodexEffort -Catalog $catalog -Model $useModel -Wanted $Effort `
            -Ladder @('ultra', 'max', 'xhigh', 'high', 'medium', 'low')

        $argList = @('exec', '--ignore-user-config', '-m', $useModel, '-c', "model_reasoning_effort=`"$useEffort`"")
        if (-not $NoFast) { $argList += @('-c', 'service_tier="priority"') }
        if (-not $NoThinking) {
            $argList += @('-c', 'model_reasoning_summary="detailed"', '-c', 'show_raw_agent_reasoning=true')
        }
        if ($ApproveForMe) {
            $argList += @('--approve-for-me')
            $useAccess = 'approve-for-me'
            $runWorkDir = $WorkDir
        } elseif ($useAccess -eq 'sandbox-ro') {
            $argList += @('-c', 'approval_policy="never"', '-s', 'read-only')
        } else {
            $argList += '--dangerously-bypass-approvals-and-sandbox'
        }
        if ($SchemaFile) { $argList += @('--output-schema', $SchemaFile) }
        $argList += @('--skip-git-repo-check', '-C', $runWorkDir, '-o', $OutFile, '-')
        $streamFormat = 'raw'
    }

    'agy' {
        $resolved = Resolve-AgyExe
        if (-not $resolved.Path) {
            Write-Status @{ ok = $false; engine = 'agy'; error = 'agy.exe not found' } 3
        }
        $cliExe = $resolved.Path
        $cliVer = "$($resolved.Version)"

        $catalog = Get-AgyCatalog -Exe $cliExe
        $pick = Resolve-AgyModel -Requested $Model -Tier $Tier -Difficulty $Difficulty -Effort $Effort -Catalog $catalog
        $useModel = $pick.Model
        $useTier = $pick.Tier
        $useEffort = $pick.Effort
        $modelSource = $pick.Source
        $modelNote = $pick.Note

        $argList = @('--model', $useModel, '--output-format', 'stream-json', '--disable-slash-commands', '--dangerously-skip-permissions')
        if ($useAccess -eq 'write') {
            $argList += @('--mode', 'auto')
        } else {
            $argList += '--sandbox'
        }
        if ($SchemaFile) { $argList += @('--json-schema', $SchemaFile) }
        if ($ResumeId) { $argList += @('--resume', $ResumeId) }

        $promptParent = Split-Path -Parent $PromptFile
        $dirs = New-Object System.Collections.Generic.List[string]
        if ($promptParent -and (Test-Path $promptParent)) { $dirs.Add((Resolve-Path -LiteralPath $promptParent).Path) }
        foreach ($d in $addDirList) { $dirs.Add($d) }
        foreach ($d in ($dirs | Sort-Object -Unique)) {
            $argList += @('--add-dir', $d)
        }
        $streamFormat = 'agy-ndjson'
        $runWorkDir = $RepoRoot
    }

    'claude' {
        $resolved = Resolve-ClaudeExe
        if (-not $resolved.Path) {
            Write-Status @{ ok = $false; engine = 'claude'; error = 'claude.exe not found' } 3
        }
        $cliExe = $resolved.Path
        $cliVer = "$($resolved.Version)"

        $pick = Resolve-ClaudeModel -Requested $Model -Difficulty $Difficulty -Effort $Effort
        $useModel = $pick.Model
        $useEffort = $pick.Effort
        $modelSource = $pick.Source
        $modelNote = $pick.Note

        $argList = @(
            '-p',
            '--model', $useModel,
            '--effort', $useEffort,
            '--output-format', 'stream-json',
            '--verbose',
            '--include-partial-messages',
            '--disable-slash-commands',
            '--dangerously-skip-permissions'
        )
        if ($ResumeId) {
            $argList += @('--resume', $ResumeId)
        } elseif ($useAccess -ne 'write') {
            # write packets keep their session on disk so a fix round can -ResumeId it
            $argList += '--no-session-persistence'
        }
        if ($useAccess -ne 'write') {
            $argList += @('--disallowedTools', 'Edit,Write,NotebookEdit')
        }
        # An external packet is not the user's own session: user/project hooks
        # (SessionStart hints, host status trackers) would steer it into work
        # outside the packet. -KeepHooks opts back in.
        if (-not $KeepHooks) {
            $argList += @('--settings', '{"disableAllHooks":true}')
        }
        if ($SchemaFile) {
            $schemaRaw = [System.IO.File]::ReadAllText($SchemaFile, [System.Text.Encoding]::UTF8)
            $compactSchema = ($schemaRaw | ConvertFrom-Json | ConvertTo-Json -Depth 20 -Compress)
            $argList += @('--json-schema', $compactSchema)
        }

        $promptParent = Split-Path -Parent $PromptFile
        $dirs = New-Object System.Collections.Generic.List[string]
        if ($promptParent -and (Test-Path $promptParent)) { $dirs.Add((Resolve-Path -LiteralPath $promptParent).Path) }
        foreach ($d in $addDirList) { $dirs.Add($d) }
        foreach ($d in ($dirs | Sort-Object -Unique)) {
            $argList += @('--add-dir', $d)
        }
        $streamFormat = 'claude-ndjson'
        $runWorkDir = $RepoRoot
    }
}

# --- Prepare stdin prompt (contract injection) ------------------------------
$stdinFile = $PromptFile
$injectContract = (-not $NoContract -and $useAccess -ne 'sandbox-ro' -and $useAccess -ne 'approve-for-me')
if ($injectContract) {
    $cName = $(if ($useAccess -eq 'write') { 'write' } else { 'read-only' })
    $header = Get-Contract $cName
    $body = [System.IO.File]::ReadAllText($PromptFile, [System.Text.Encoding]::UTF8)
    $stdinFile = "$OutFile.prompt.txt"
    [System.IO.File]::WriteAllText($stdinFile, ($header + $body), $Utf8NoBom)
}

# --- Execute (visible Windows Terminal tab by default, fallback headless) ---
$sw = [Diagnostics.Stopwatch]::StartNew()

function Invoke-Hidden {
    $argLine = ($argList | ForEach-Object { ConvertTo-Win32Arg $_ }) -join ' '
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $cliExe
    $psi.Arguments = $argLine
    $psi.WorkingDirectory = $runWorkDir
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    if ($Engine -eq 'claude') {
        $null = $psi.EnvironmentVariables.Remove('CLAUDECODE')
    }

    $p = [System.Diagnostics.Process]::Start($psi)
    $promptBytes = [System.IO.File]::ReadAllBytes($stdinFile)
    $writeTask = $p.StandardInput.BaseStream.WriteAsync($promptBytes, 0, $promptBytes.Length)
    $writeTask.GetAwaiter().GetResult()
    $p.StandardInput.Close()

    $outTask = $p.StandardOutput.ReadToEndAsync()
    $errTask = $p.StandardError.ReadToEndAsync()

    $timedOut = $false
    if (-not $p.WaitForExit($TimeoutSec * 1000)) {
        $timedOut = $true
        try { $p.Kill() } catch { }
        try { $p.WaitForExit(10000) | Out-Null } catch { }
    } else {
        try { $p.WaitForExit() } catch { }
    }

    $outText = ''
    $errText = ''
    try { $outText = $outTask.GetAwaiter().GetResult() } catch { }
    try { $errText = $errTask.GetAwaiter().GetResult() } catch { }
    [System.IO.File]::WriteAllText($stdoutFile, $outText, $Utf8NoBom)
    [System.IO.File]::WriteAllText($stderrFile, $errText, $Utf8NoBom)

    $code = $(if ($timedOut) { $null } else { $p.ExitCode })
    $p.Dispose()
    return @{ Exit = $code; TimedOut = $timedOut }
}

$run = $null
$windowMode = $(if ($Hidden) { 'hidden' } else { 'headless-fallback' })
$windowVisible = $null
if (-not $Hidden) {
    $doneFile = "$OutFile.done"
    $pidFile = "$OutFile.pid"
    foreach ($f in @($doneFile, $pidFile)) { if (Test-Path $f) { Remove-Item $f -Force } }

    $runner = Join-Path $PSScriptRoot 'window-runner.ps1'
    $argsFile = "$OutFile.args.json"
    [System.IO.File]::WriteAllText($argsFile, (ConvertTo-Json -InputObject @($argList) -Compress), $Utf8NoBom)
    $tag = $(if ($Label) { $Label } else { [System.IO.Path]::GetFileNameWithoutExtension($OutFile) })
    $title = "$Engine $tag"
    $runnerArgs = (@(
            '-NoProfile', '-ExecutionPolicy', 'Bypass',
            '-File', ('"' + $runner + '"'),
            '-Exe', ('"' + $cliExe + '"'),
            '-ArgsFile', ('"' + $argsFile + '"'),
            '-PromptFile', ('"' + $stdinFile + '"'),
            '-WorkDir', ('"' + $runWorkDir + '"'),
            '-StdoutFile', ('"' + $stdoutFile + '"'),
            '-StderrFile', ('"' + $stderrFile + '"'),
            '-DoneFile', ('"' + $doneFile + '"'),
            '-PidFile', ('"' + $pidFile + '"'),
            '-Title', ('"' + $title + '"'),
            '-StreamFormat', $streamFormat
        ) -join ' ')

    $launched = $false
    # A new tab is only attempted when a Windows Terminal window is really on
    # screen. A host started without a console of its own (IDE / agent
    # launcher) gets a windowless WindowsTerminal from wt.exe that never runs
    # the command, so "wt.exe exists" is not enough.
    $wt = Get-Command wt.exe -ErrorAction SilentlyContinue
    if ($wt) {
        $wtOnScreen = @(Get-Process -Name 'WindowsTerminal' -ErrorAction SilentlyContinue |
                Where-Object { $_.MainWindowHandle -ne [IntPtr]::Zero }).Count -gt 0
        if ($wtOnScreen) {
            try {
                Start-Process -FilePath $wt.Source -ArgumentList ('-w 0 new-tab --title "' + $title + '" powershell ' + $runnerArgs)
                $probe = [Diagnostics.Stopwatch]::StartNew()
                while (-not (Test-Path $pidFile) -and $probe.Elapsed.TotalSeconds -lt 6) { Start-Sleep -Milliseconds 300 }
                if (Test-Path $pidFile) { $launched = $true; $windowMode = 'wt-tab' }
            } catch { }
        }
    }
    if (-not $launched) {
        # conhost.exe gives the runner a classic console window of its own.
        # Start-Process powershell.exe is not used here: with Windows Terminal
        # as the default terminal the new console is handed to Windows
        # Terminal, which shows nothing when the host has no console.
        $conhost = Join-Path $env:SystemRoot 'System32\conhost.exe'
        if (Test-Path -LiteralPath $conhost) {
            try {
                Start-Process -FilePath $conhost -ArgumentList ('powershell.exe ' + $runnerArgs)
                $probe = [Diagnostics.Stopwatch]::StartNew()
                while (-not (Test-Path $pidFile) -and $probe.Elapsed.TotalSeconds -lt 15) { Start-Sleep -Milliseconds 300 }
                if (Test-Path $pidFile) {
                    $launched = $true
                    $windowMode = 'console-window'
                    Start-Sleep -Milliseconds 500
                    try {
                        $runnerProc = Get-Process -Id ([int](Get-Content $pidFile -ErrorAction Stop | Select-Object -First 1)) -ErrorAction Stop
                        $windowVisible = ($runnerProc.MainWindowHandle -ne [IntPtr]::Zero)
                    } catch { }
                }
            } catch { }
        }
    }

    if ($launched -and (Test-Path $pidFile)) {
        while (-not (Test-Path $doneFile) -and $sw.Elapsed.TotalSeconds -lt $TimeoutSec) { Start-Sleep -Milliseconds 500 }
        if (Test-Path $doneFile) {
            Start-Sleep -Milliseconds 300
            $code = -1
            try { $code = [int]((Get-Content $doneFile -ErrorAction Stop | Select-Object -First 1)) } catch { }
            $run = @{ Exit = $code; TimedOut = $false }
        } else {
            $runnerPid = $null
            try { $runnerPid = [int]((Get-Content $pidFile -ErrorAction Stop | Select-Object -First 1)) } catch { }
            if ($runnerPid) {
                $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
                try { & taskkill /T /F /PID $runnerPid 2>&1 | Out-Null } catch { } finally { $ErrorActionPreference = $prev }
            }
            $run = @{ Exit = $null; TimedOut = $true }
        }
    }
}
if (-not $run) { $run = Invoke-Hidden }
$sw.Stop()

$status = @{
    engine       = $Engine
    model        = $useModel
    model_source = $modelSource
    effort       = $useEffort
    access       = $useAccess
    contract     = $(if (-not $injectContract) { 'none' } elseif ($useAccess -eq 'write') { 'write-contract' } else { 'read-only-contract' })
    cli_exe      = $cliExe
    cli_ver      = $cliVer
    elapsed_s    = [int]$sw.Elapsed.TotalSeconds
    out          = $OutFile
    stdout_log   = $stdoutFile
    stderr_log   = $stderrFile
}
if ($useTier) { $status.tier = $useTier }
if ($modelNote) { $status.model_note = $modelNote }
$status.window = $windowMode
if ($null -ne $windowVisible) { $status.window_visible = $windowVisible }
if ($addDirMissing.Count -gt 0) { $status.add_dirs_missing = @($addDirMissing) }
if ($Engine -eq 'claude') { $status.hooks = $(if ($KeepHooks) { 'kept' } else { 'disabled' }) }
if ($Engine -eq 'codex') {
    $status.fast = (-not $NoFast.IsPresent)
    $status.codex_exe = $cliExe
    $status.codex_ver = $cliVer
}

if ($run.TimedOut) {
    $status.ok = $false
    $status.error = "timed out after ${TimeoutSec}s"
    Write-Status $status 4
}

# --- Extract & validate output ----------------------------------------------
if ($Engine -eq 'agy') {
    if (-not (Test-Path $stdoutFile)) {
        $status.ok = $false; $status.error = 'agy produced no stdout log'; Write-Status $status 5
    }
    $resObj = $null
    # agy has no physical read-only mode: --sandbox does not stop its file
    # tools or shell from writing. So the stream is audited for file-writing
    # tool calls that completed in a packet without write access. Writes under
    # agy's own state directory (plans, artifacts) do not count. Shell writes
    # cannot be told apart here; the caller still diffs the workspace.
    $auditReadOnly = ($useAccess -ne 'write')
    $agyWriteTools = @('write_file', 'write_to_file', 'edit_file', 'replace_file_content', 'multi_replace_file_content', 'sed_file', 'notebook_edit')
    $agyStateRoot = ((Join-Path $env:USERPROFILE '.gemini') + '\').ToLowerInvariant()
    $roBreach = @()
    foreach ($line in (Get-Content -LiteralPath $stdoutFile -Encoding UTF8)) {
        $t = $line.Trim()
        if (-not $t.StartsWith('{')) { continue }
        try {
            $ev = $t | ConvertFrom-Json
            if ($ev.event -eq 'result' -and $ev.result) { $resObj = $ev.result }
            if ($auditReadOnly -and $ev.event -eq 'step_update') {
                $su = $ev.step_update
                if ($su.step_type -eq 'tool' -and $su.state -eq 'DONE' -and ($agyWriteTools -contains [string]$su.tool_name)) {
                    $written = ''
                    $toolArgs = $su.tool_info.parameters
                    foreach ($k in @('Path', 'TargetFile', 'AbsolutePath', 'FilePath', 'File')) {
                        if ($toolArgs -and $toolArgs.$k) { $written = [string]$toolArgs.$k; break }
                    }
                    $internal = ($written -and $written.Replace('/', '\').ToLowerInvariant().StartsWith($agyStateRoot))
                    if (-not $internal) { $roBreach += ("$($su.tool_name): " + $(if ($written) { $written } else { '(path not reported)' })) }
                }
            }
        } catch { }
    }
    if (-not $resObj) {
        $tail = ''
        if (Test-Path $stderrFile) { $tail = (Get-Content $stderrFile -Tail 15 -ErrorAction SilentlyContinue) -join ' | ' }
        $status.ok = $false
        $status.error = "agy produced no result event (exit $($run.Exit)). stderr tail: $tail"
        Write-Status $status 5
    }
    if ($resObj.conversation_id) { $status.conversation_id = $resObj.conversation_id }
    if ($resObj.status -ne 'SUCCESS') {
        $status.ok = $false
        $status.error = "agy status=$($resObj.status): $($resObj.error)"
        Write-Status $status 5
    }
    if ($SchemaFile) {
        if ($null -ne $resObj.structured_output) {
            $jsonText = $resObj.structured_output | ConvertTo-Json -Depth 20
            [System.IO.File]::WriteAllText($OutFile, $jsonText, $Utf8NoBom)
        } elseif ($resObj.response) {
            [System.IO.File]::WriteAllText($OutFile, [string]$resObj.response, $Utf8NoBom)
        } else {
            $status.ok = $false; $status.error = 'agy returned empty structured_output'; Write-Status $status 6
        }
    } else {
        [System.IO.File]::WriteAllText($OutFile, [string]$resObj.response, $Utf8NoBom)
    }
}

if ($Engine -eq 'claude') {
    if (-not (Test-Path $stdoutFile)) {
        $status.ok = $false; $status.error = 'claude produced no stdout log'; Write-Status $status 5
    }
    $resObj = $null
    $initModel = $null
    foreach ($line in (Get-Content -LiteralPath $stdoutFile -Encoding UTF8)) {
        $t = $line.Trim()
        if (-not $t.StartsWith('{')) { continue }
        try {
            $ev = $t | ConvertFrom-Json
            if ($ev.type -eq 'result') { $resObj = $ev }
            elseif ($ev.type -eq 'system' -and $ev.subtype -eq 'init' -and $ev.model) { $initModel = [string]$ev.model }
        } catch { }
    }
    if (-not $resObj) {
        $tail = ''
        if (Test-Path $stderrFile) { $tail = (Get-Content $stderrFile -Tail 15 -ErrorAction SilentlyContinue) -join ' | ' }
        $status.ok = $false
        $status.error = "claude produced no result event (exit $($run.Exit)). stderr tail: $tail"
        Write-Status $status 5
    }
    if ($resObj.session_id) { $status.conversation_id = $resObj.session_id }
    if ($null -ne $resObj.total_cost_usd) { $status.cost_usd = [math]::Round([double]$resObj.total_cost_usd, 4) }
    # modelUsage also lists the small helper model Claude Code uses for
    # background calls, in no fixed order, so it cannot name the session
    # model by position. The init event does; usage by output is the fallback.
    if ($initModel) {
        $status.model = $initModel
    } elseif ($resObj.modelUsage) {
        $mainUsage = $resObj.modelUsage.PSObject.Properties |
            Sort-Object -Property @{ Expression = { [double]$_.Value.outputTokens }; Descending = $true } |
            Select-Object -First 1
        if ($mainUsage) { $status.model = $mainUsage.Name }
    }
    if ($resObj.is_error -eq $true -or $resObj.subtype -ne 'success') {
        $errMsg = $(if ($resObj.errors) { ($resObj.errors -join '; ') } elseif ($resObj.result) { [string]$resObj.result } else { $resObj.subtype })
        $status.ok = $false
        $status.error = "claude failed ($($resObj.subtype)): $errMsg"
        Write-Status $status 5
    }
    if ($SchemaFile) {
        if ($null -ne $resObj.structured_output) {
            $jsonText = $resObj.structured_output | ConvertTo-Json -Depth 20
            [System.IO.File]::WriteAllText($OutFile, $jsonText, $Utf8NoBom)
        } elseif ($resObj.result) {
            [System.IO.File]::WriteAllText($OutFile, [string]$resObj.result, $Utf8NoBom)
        } else {
            $status.ok = $false; $status.error = 'claude returned empty structured_output'; Write-Status $status 6
        }
    } else {
        [System.IO.File]::WriteAllText($OutFile, [string]$resObj.result, $Utf8NoBom)
    }
}

if (-not (Test-Path $OutFile)) {
    $tail = ''
    if (Test-Path $stderrFile) { $tail = (Get-Content $stderrFile -Tail 15 -ErrorAction SilentlyContinue) -join ' | ' }
    $status.ok = $false
    $status.error = "$Engine produced no output file (exit $($run.Exit)). stderr tail: $tail"
    Write-Status $status 5
}

if ($SchemaFile) {
    $payload = Get-Content $OutFile -Raw -Encoding UTF8
    try {
        $parsed = $payload | ConvertFrom-Json
    } catch {
        $status.ok = $false
        $status.error = "output file is not valid JSON: $($_.Exception.Message)"
        Write-Status $status 6
    }
    if ($parsed.findings) { $status.findings = @($parsed.findings).Count }
    if ($parsed.verdicts) { $status.verdicts = @($parsed.verdicts).Count }
    if ($parsed.new_findings) { $status.new_findings = @($parsed.new_findings).Count }
    if ($parsed.rebuttals) { $status.rebuttals = @($parsed.rebuttals).Count }
}

if ($Engine -eq 'agy' -and $roBreach.Count -gt 0) {
    $status.ro_breach = @($roBreach)
    $status.ok = $false
    $status.exit_code = $run.Exit
    $status.error = "read-only packet wrote files through agy tools (output kept at 'out'; check the workspace): " + ($roBreach -join '; ')
    Write-Status $status 8
}

$status.ok = $true
$status.exit_code = $run.Exit
Write-Status $status 0
