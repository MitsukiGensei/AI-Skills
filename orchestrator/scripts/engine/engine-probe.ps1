#requires -Version 5.1
<#
.SYNOPSIS
    Pre-flight availability probe for claude, codex, and agy CLIs.

.DESCRIPTION
    Static check: installed executable, version, auth file / key presence, model resolution.
    -Live adds a real round trip per installed CLI on its cheapest model (claude haiku,
    codex newest luna tier, agy carbon-low): a CLI can be installed yet logged out, out of
    quota, or holding a dead API key, and only a real call tells. The three calls run in
    parallel; each must answer with a fixed token inside -LiveTimeoutSec.

    Also carries the user's one-time decision on multi-vendor parallel development. It is
    stored in the user directory (%USERPROFILE%\.claude\orchestrator\engines.json), so every
    workspace and every later run reads the same answer and the question is asked once.
      -SetMultiVendor allow|deny   record the decision
      -SetMultiVendor unset        forget it (the next run asks again)

    Prints ONE compact JSON line on stdout. Pure ASCII.
    Exit code: 0 when at least one engine is available (with -Live: usable), else 1.
#>
[CmdletBinding()]
param(
    [string[]]$Engines = @('claude', 'codex', 'agy'),
    [switch]$Live,
    [int]$LiveTimeoutSec = 90,
    [ValidateSet('', 'allow', 'deny', 'unset')][string]$SetMultiVendor = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Off

foreach ($lib in @('codex-model.ps1', 'agy-model.ps1', 'claude-model.ps1')) {
    . (Join-Path $PSScriptRoot $lib)
}

$Utf8NoBom = New-Object System.Text.UTF8Encoding $false
$ConsentFile = Join-Path $env:USERPROFILE '.claude\orchestrator\engines.json'
$ProbeToken = 'ORCH_PROBE_OK'
# The token never appears literally in the prompt, so an echoed prompt cannot pass the check.
$ProbePrompt = 'Liveness probe. Do not use any tools. Reply with exactly one word: the three parts ORCH, PROBE and OK joined by underscores.'

function ConvertTo-ProbeArg {
    param([string]$Arg)
    if ($null -eq $Arg -or $Arg.Length -eq 0) { return '""' }
    if ($Arg -notmatch '[\s"]') { return $Arg }
    return '"' + ($Arg -replace '(\\*)"', '$1$1\"' -replace '(\\+)$', '$1$1') + '"'
}

function Start-LiveProbe {
    param([string]$Exe, [string[]]$CliArgs, [string]$WorkDir)
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Exe
    $psi.Arguments = (($CliArgs | ForEach-Object { ConvertTo-ProbeArg $_ }) -join ' ')
    $psi.WorkingDirectory = $WorkDir
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
    $p = [System.Diagnostics.Process]::Start($psi)
    $outTask = $p.StandardOutput.ReadToEndAsync()
    $errTask = $p.StandardError.ReadToEndAsync()
    $bytes = [System.Text.Encoding]::ASCII.GetBytes($ProbePrompt)
    $p.StandardInput.BaseStream.Write($bytes, 0, $bytes.Length)
    $p.StandardInput.Close()
    return @{ Proc = $p; Out = $outTask; Err = $errTask; Started = [DateTime]::UtcNow }
}

function Get-ShortText {
    param([string]$Text, [int]$Max = 240)
    if (-not $Text) { return $null }
    $t = ($Text -replace '[^\x20-\x7E]', ' ' -replace '\s+', ' ').Trim()
    if ($t.Length -gt $Max) { $t = $t.Substring($t.Length - $Max) }
    return $t
}

# --- multi-vendor decision: write first, then read ---------------------------
if ($SetMultiVendor) {
    if ($SetMultiVendor -eq 'unset') {
        if (Test-Path $ConsentFile) { Remove-Item -LiteralPath $ConsentFile -Force }
    } else {
        $dir = Split-Path $ConsentFile -Parent
        if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
        $rec = [ordered]@{
            multi_vendor = $SetMultiVendor
            decided_at   = (Get-Date).ToString('yyyy-MM-ddTHH:mm:sszzz')
            note         = 'orchestrator: may packets go to other vendors'' CLIs (claude / codex / agy) in parallel. Change with engine-probe.ps1 -SetMultiVendor allow|deny|unset.'
        }
        [System.IO.File]::WriteAllText($ConsentFile, (($rec | ConvertTo-Json) + "`r`n"), $Utf8NoBom)
    }
}
$consent = 'unset'
$decidedAt = $null
if (Test-Path $ConsentFile) {
    try {
        $c = Get-Content -LiteralPath $ConsentFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($c.multi_vendor -in @('allow', 'deny')) { $consent = [string]$c.multi_vendor; $decidedAt = [string]$c.decided_at }
    } catch { $consent = 'unset' }
}

# --- static check ------------------------------------------------------------
$results = [ordered]@{}
$installed = @()
$available = @()
$liveSpec = @{}

foreach ($eng in $Engines) {
    switch ($eng) {
        'claude' {
            $exe = Resolve-ClaudeExe
            $cred = Join-Path $env:USERPROFILE '.claude\.credentials.json'
            $hasAuth = (Test-Path $cred) -or [bool]$env:ANTHROPIC_API_KEY -or [bool]$env:CLAUDE_CODE_OAUTH_TOKEN
            $ok = [bool]$exe.Path -and $hasAuth
            if ($exe.Path) { $installed += 'claude' }
            if ($ok) { $available += 'claude' }
            $pick = Resolve-ClaudeModel -Difficulty 'high' -Effort 'high'
            $low = Resolve-ClaudeModel -Difficulty 'trivial' -Effort 'low'
            $results['claude'] = [ordered]@{
                available    = $ok
                exe          = $exe.Path
                version      = $(if ($exe.Version) { "$($exe.Version)" } else { $null })
                auth_present = $hasAuth
                default_high = $pick.Model
                lowest       = $low.Model
            }
            if ($exe.Path) {
                $liveSpec['claude'] = @{
                    Exe  = $exe.Path
                    Args = @('-p', '--model', $low.Model, '--no-session-persistence', '--disable-slash-commands',
                        '--disallowedTools', 'Bash,Edit,Write,NotebookEdit', '--settings', '{"disableAllHooks":true}')
                }
            }
        }
        'codex' {
            $exe = Resolve-CodexExe
            $codexHome = $(if ($env:CODEX_HOME -and (Test-Path $env:CODEX_HOME)) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' })
            $authFile = Join-Path $codexHome 'auth.json'
            $hasAuth = (Test-Path $authFile) -or [bool]$env:OPENAI_API_KEY
            $cat = $(if ($exe.Path) { Get-CodexCatalog -Exe $exe.Path } else { @{ Models = @(); Source = 'none' } })
            $pick = Resolve-CodexModel -Requested 'auto' -Catalog $cat
            $low = Resolve-CodexModel -Requested 'auto' -Catalog $cat -Difficulty 'probe'
            $lowEffort = Resolve-CodexEffort -Catalog $cat -Model $low.Model -Wanted 'low' -Ladder @('low', 'medium', 'high')
            $ok = [bool]$exe.Path -and $hasAuth
            if ($exe.Path) { $installed += 'codex' }
            if ($ok) { $available += 'codex' }
            $results['codex'] = [ordered]@{
                available    = $ok
                exe          = $exe.Path
                version      = $(if ($exe.Version) { "$($exe.Version)" } else { $null })
                auth_present = $hasAuth
                model        = $pick.Model
                model_source = $pick.Source
                lowest       = $low.Model
            }
            if ($exe.Path) {
                $liveSpec['codex'] = @{
                    Exe  = $exe.Path
                    Args = @('exec', '--ignore-user-config', '-m', $low.Model, '-c', "model_reasoning_effort=`"$lowEffort`"",
                        '-c', 'approval_policy="never"', '-s', 'read-only', '--skip-git-repo-check', '-')
                }
            }
        }
        'agy' {
            $exe = Resolve-AgyExe
            $cat = $(if ($exe.Path) { Get-AgyCatalog -Exe $exe.Path } else { @{ Models = @(); Source = 'none'; Error = 'not found' } })
            $pureGeminiCount = 0
            foreach ($m in $cat.Models) {
                if ([string]$m.slug -match '^gemini-[0-9.]+-(neon|carbon)-(low|medium|high|xhigh)$') { $pureGeminiCount++ }
            }
            $neonPick = Resolve-AgyModel -Tier 'neon' -Effort 'high' -Catalog $cat
            $carbonPick = Resolve-AgyModel -Tier 'carbon' -Effort 'high' -Catalog $cat
            $low = Resolve-AgyModel -Difficulty 'trivial' -Catalog $cat
            $ok = [bool]$exe.Path -and ($pureGeminiCount -gt 0)
            if ($exe.Path) { $installed += 'agy' }
            if ($ok) { $available += 'agy' }
            $results['agy'] = [ordered]@{
                available         = $ok
                exe               = $exe.Path
                version           = $(if ($exe.Version) { "$($exe.Version)" } else { $null })
                pure_gemini_count = $pureGeminiCount
                neon_high         = $neonPick.Model
                carbon_high       = $carbonPick.Model
                lowest            = $low.Model
                catalog_error     = $cat.Error
            }
            if ($exe.Path) {
                $liveSpec['agy'] = @{
                    Exe  = $exe.Path
                    Args = @('--model', $low.Model, '--output-format', 'stream-json', '--disable-slash-commands',
                        '--dangerously-skip-permissions', '--sandbox')
                }
            }
        }
    }
}

# --- live round trip (parallel) -----------------------------------------------
$usable = @()
if ($Live) {
    # An empty scratch cwd keeps the CLIs from loading project instructions into a one-word call.
    $probeDir = Join-Path ([System.IO.Path]::GetTempPath()) ('orchestrator-probe-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
    New-Item -ItemType Directory -Force -Path $probeDir | Out-Null
    $running = [ordered]@{}
    foreach ($eng in $Engines) {
        if (-not $liveSpec.ContainsKey($eng)) {
            if ($results.Contains($eng)) { $results[$eng]['live'] = 'not-installed' }
            continue
        }
        try {
            $running[$eng] = Start-LiveProbe -Exe $liveSpec[$eng].Exe -CliArgs $liveSpec[$eng].Args -WorkDir $probeDir
        } catch {
            $results[$eng]['live'] = 'failed'
            $results[$eng]['live_error'] = Get-ShortText "$($_.Exception.Message)"
        }
    }
    $deadline = [DateTime]::UtcNow.AddSeconds($LiveTimeoutSec)
    foreach ($eng in @($running.Keys)) {
        $r = $running[$eng]
        $left = [int][Math]::Max(0, ($deadline - [DateTime]::UtcNow).TotalMilliseconds)
        $exited = $r.Proc.WaitForExit($left)
        if (-not $exited) {
            try { & taskkill.exe /PID $r.Proc.Id /T /F 2>$null | Out-Null } catch { }
            $results[$eng]['live'] = 'timeout'
            $results[$eng]['live_error'] = "no answer within ${LiveTimeoutSec}s"
            continue
        }
        $r.Proc.WaitForExit()
        $stdout = ''; $stderr = ''
        try { $stdout = $r.Out.Result } catch { }
        try { $stderr = $r.Err.Result } catch { }
        $secs = [Math]::Round(([DateTime]::UtcNow - $r.Started).TotalSeconds, 1)
        $results[$eng]['live_sec'] = $secs
        if ($stdout -match [regex]::Escape($ProbeToken)) {
            $results[$eng]['live'] = 'ok'
            $usable += $eng
        } else {
            $results[$eng]['live'] = 'failed'
            $results[$eng]['live_exit'] = $r.Proc.ExitCode
            $tail = $(if ($stderr -and $stderr.Trim()) { $stderr } else { $stdout })
            $results[$eng]['live_error'] = Get-ShortText $tail
        }
    }
    try { Remove-Item -LiteralPath $probeDir -Recurse -Force -ErrorAction SilentlyContinue } catch { }
    # With a live result in hand, "available" means "answered", not "looks configured".
    foreach ($eng in $Engines) {
        if ($results.Contains($eng)) { $results[$eng]['available'] = ($usable -contains $eng) }
    }
    $available = @($usable)
}

$priority = @()
foreach ($cand in @('agy', 'claude', 'codex')) {
    if ($available -contains $cand) { $priority += $cand }
}

# Each CLI is a different vendor, so two or more answering CLIs means a multi-vendor choice exists.
$askUser = ($Live -and $available.Count -ge 2 -and $consent -eq 'unset')

$out = [ordered]@{
    ok                = ($available.Count -gt 0)
    live              = [bool]$Live
    installed         = @($installed)
    available         = @($available)
    recommended_order = $priority
    multi_vendor      = [ordered]@{
        consent    = $consent
        decided_at = $decidedAt
        ask_user   = $askUser
        file       = $ConsentFile
    }
    engines           = $results
}
($out | ConvertTo-Json -Depth 6 -Compress)
if ($available.Count -gt 0) { exit 0 } else { exit 1 }
