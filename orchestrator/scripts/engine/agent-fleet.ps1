#requires -Version 5.1
<#
.SYNOPSIS
    Launch and supervise a heterogeneous FLEET of parallel CLI agents (agy / claude / codex)
    for the `orchestrator` skill.

.DESCRIPTION
    Generalized upgrade of codex-fleet.ps1. Each packet in manifest.packets may specify:
      - engine: 'codex' | 'agy' | 'claude' (defaults to manifest.defaultEngine or 'agy')
      - difficulty: 'trivial' | 'low' | 'medium' | 'high' (picks the model per engine: claude haiku/sonnet/opus,
        agy hydrogen-low/carbon/neon, codex sol/sol/flagship)
      - tier: 'auto' | 'neon' | 'carbon'
      - effort: 'low' | 'medium' | 'high' | 'xhigh' | 'max' | 'ultra'
      - model: 'auto' or explicit slug
      - role: 'dev' | 'review' | 'design' | 'probe' (review/design go to sealed temp outDir)
      - access / allowWrite / schemaFile / timeoutSec / outDir / repoRoot / addDirs
      - keepHooks: claude only; keep the user's and project's hooks (off by default)

    Every child launches in a VISIBLE Windows Terminal tab by default via engine-agent.ps1
    unless -Hidden is passed. Pure ASCII for PS 5.1 compatibility.
#>
[CmdletBinding(DefaultParameterSetName = 'Launch')]
param(
    [Parameter(Mandatory = $true, ParameterSetName = 'Launch')][string]$Manifest,
    [Parameter(ParameterSetName = 'Launch')][ValidateRange(1, 6)][int]$MaxParallel = 0,
    [Parameter(ParameterSetName = 'Launch')][string]$SealedRoot,
    [Parameter(ParameterSetName = 'Launch')][switch]$Hidden,
    [Parameter(ParameterSetName = 'Launch')][switch]$NoFast,
    [Parameter(ParameterSetName = 'Launch')][int]$PollMs = 2000,

    [Parameter(Mandatory = $true, ParameterSetName = 'Status')][switch]$Status,
    [Parameter(Mandatory = $true, ParameterSetName = 'Collect')][switch]$Collect,

    [Parameter(Mandatory = $true, ParameterSetName = 'Status')]
    [Parameter(Mandatory = $true, ParameterSetName = 'Collect')][string]$FleetFile,

    [Parameter(Mandatory = $true, ParameterSetName = 'Collect')][string]$Into
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Off

$Utf8NoBom = New-Object System.Text.UTF8Encoding $false

function Write-Json {
    param($Data, [int]$ExitCode = 0)
    ($Data | ConvertTo-Json -Depth 8 -Compress)
    exit $ExitCode
}

function Save-Fleet {
    param($Fleet, [string]$Path)
    $tmp = "$Path.tmp"
    [System.IO.File]::WriteAllText($tmp, ($Fleet | ConvertTo-Json -Depth 8), $Utf8NoBom)
    Move-Item -LiteralPath $tmp -Destination $Path -Force
}

function Read-Fleet {
    param([string]$Path)
    if (-not (Test-Path $Path)) { Write-Json @{ ok = $false; error = "fleet file not found: $Path" } 2 }
    return (Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json)
}

function Test-Alive {
    param($ProcId)
    if (-not $ProcId) { return $false }
    return [bool](Get-Process -Id ([int]$ProcId) -ErrorAction SilentlyContinue)
}

function Read-ChildStatus {
    param([string]$Path)
    if (-not (Test-Path $Path)) { return $null }
    $raw = (Get-Content -LiteralPath $Path -Raw -Encoding UTF8)
    if (-not $raw) { return $null }
    $line = ($raw -split "`n" | Where-Object { $_.Trim().StartsWith('{') } | Select-Object -Last 1)
    if (-not $line) { return $null }
    try { return ($line | ConvertFrom-Json) } catch { return $null }
}

function Get-Summary {
    param($Fleet)
    $packets = @()
    foreach ($p in $Fleet.packets) {
        $packets += [ordered]@{
            id         = $p.id
            engine     = $(if ($p.engine) { $p.engine } else { 'codex' })
            role       = $p.role
            access     = $p.access
            model      = $p.model
            tier       = $p.tier
            effort     = $p.effort
            state      = $p.state
            exit       = $p.exit
            ok         = $p.ok
            error      = $p.error
            elapsed_s  = $p.elapsed_s
            conversation_id = $p.conversationId
            out        = $p.outFile
            status     = $p.statusFile
            stdout_log = "$($p.outFile).stdout.log"
            stderr_log = "$($p.outFile).stderr.log"
        }
    }
    return [ordered]@{
        ok        = @($Fleet.packets | Where-Object { $_.state -eq 'failed' }).Count -eq 0
        fleet_id  = $Fleet.fleetId
        fleetFile = $Fleet.fleetFile
        total     = @($Fleet.packets).Count
        done      = @($Fleet.packets | Where-Object { $_.state -eq 'done' }).Count
        failed    = @($Fleet.packets | Where-Object { $_.state -eq 'failed' }).Count
        running   = @($Fleet.packets | Where-Object { $_.state -eq 'running' }).Count
        pending   = @($Fleet.packets | Where-Object { $_.state -eq 'pending' }).Count
        packets   = $packets
    }
}

# --- -Status ----------------------------------------------------------------
if ($Status) {
    $fleet = Read-Fleet $FleetFile
    foreach ($p in $fleet.packets) {
        if ($p.state -eq 'running' -and -not (Test-Alive $p.procId)) {
            $st = Read-ChildStatus $p.statusFile
            if ($st) {
                $p.state = $(if ($st.ok) { 'done' } else { 'failed' })
                $p.ok = $st.ok; $p.error = $st.error; $p.elapsed_s = $st.elapsed_s
                if ($st.conversation_id) { $p.conversationId = [string]$st.conversation_id }
                $p | Add-Member -NotePropertyName model -NotePropertyValue $st.model -Force
                if ($st.tier) { $p | Add-Member -NotePropertyName tier -NotePropertyValue $st.tier -Force }
                if ($st.effort) { $p | Add-Member -NotePropertyName effort -NotePropertyValue $st.effort -Force }
            } else {
                $p.state = 'failed'; $p.error = 'child exited without status JSON'
            }
        }
    }
    Write-Json (Get-Summary $fleet) 0
}

# --- -Collect ---------------------------------------------------------------
if ($Collect) {
    $fleet = Read-Fleet $FleetFile
    $unfinished = @($fleet.packets | Where-Object { $_.state -notin @('done', 'failed') })
    if ($unfinished.Count -gt 0) {
        Write-Json @{ ok = $false; error = "fleet still running: $(($unfinished | ForEach-Object { $_.id }) -join ',')" } 3
    }
    if (-not (Test-Path $Into)) { New-Item -ItemType Directory -Force -Path $Into | Out-Null }
    $logDir = Join-Path $Into 'logs'
    if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Force -Path $logDir | Out-Null }

    $moved = @()
    foreach ($p in $fleet.packets) {
        $ext = $(if ($p.schemaFile) { '.json' } else { '.md' })
        $dest = Join-Path $Into ("$($p.id)$ext")
        if (Test-Path $p.outFile) { Copy-Item -LiteralPath $p.outFile -Destination $dest -Force }
        foreach ($suffix in @('.stdout.log', '.stderr.log')) {
            $src = "$($p.outFile)$suffix"
            if (Test-Path $src) { Copy-Item -LiteralPath $src -Destination (Join-Path $logDir "$($p.id)$suffix") -Force }
        }
        if (Test-Path $p.statusFile) { Copy-Item -LiteralPath $p.statusFile -Destination (Join-Path $logDir "$($p.id).status.json") -Force }
        $moved += [ordered]@{
            id     = $p.id
            engine = $(if ($p.engine) { $p.engine } else { 'codex' })
            model  = $p.model
            state  = $p.state
            file   = $dest
            exists = (Test-Path $dest)
        }
    }
    Write-Json @{ ok = $true; into = $Into; collected = $moved } 0
}

# --- -Launch ----------------------------------------------------------------
if (-not (Test-Path $Manifest)) { Write-Json @{ ok = $false; error = "manifest not found: $Manifest" } 2 }

$mf = $null
try { $mf = Get-Content -LiteralPath $Manifest -Raw -Encoding UTF8 | ConvertFrom-Json }
catch { Write-Json @{ ok = $false; error = "manifest is not valid JSON: $($_.Exception.Message)" } 2 }

if (-not $mf.packets -or @($mf.packets).Count -eq 0) {
    Write-Json @{ ok = $false; error = 'manifest has no packets' } 2
}

$repoRootDefault = $mf.repoRoot
if (-not $repoRootDefault) { Write-Json @{ ok = $false; error = 'manifest.repoRoot is required' } 2 }
if (-not (Test-Path $repoRootDefault)) { Write-Json @{ ok = $false; error = "repoRoot not found: $repoRootDefault" } 2 }
$repoRootDefault = (Resolve-Path -LiteralPath $repoRootDefault).Path

$workDir = $mf.workDir
if (-not $workDir) { $workDir = Join-Path (Split-Path -Parent (Resolve-Path -LiteralPath $Manifest).Path) 'fleet' }
if (-not (Test-Path $workDir)) { New-Item -ItemType Directory -Force -Path $workDir | Out-Null }
$workDir = (Resolve-Path -LiteralPath $workDir).Path

if ($MaxParallel -le 0) {
    $MaxParallel = $(if ($mf.maxParallel) { [int]$mf.maxParallel } else { 3 })
}
if ($MaxParallel -gt 6) { $MaxParallel = 6 }

if (-not $SealedRoot) { $SealedRoot = Join-Path $env:TEMP 'orchestrator-sealed' }

$fleetId = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + ([guid]::NewGuid().ToString('N').Substring(0, 4))
$fleetFilePath = Join-Path $workDir "fleet-$fleetId.json"
$agentScript = Join-Path $PSScriptRoot 'engine-agent.ps1'
if (-not (Test-Path $agentScript)) { Write-Json @{ ok = $false; error = "engine-agent.ps1 not found next to agent-fleet.ps1" } 3 }

$defaultEngine = $(if ($mf.defaultEngine) { [string]$mf.defaultEngine } else { 'agy' })

$packets = @()
$seenIds = @{}
$seenDirs = @{}
foreach ($raw in $mf.packets) {
    $id = [string]$raw.id
    if (-not $id -or $id -notmatch '^[A-Za-z0-9._-]{1,64}$') {
        Write-Json @{ ok = $false; error = "bad packet id: '$id' (allowed: A-Za-z0-9._-)" } 2
    }
    if ($seenIds.ContainsKey($id)) { Write-Json @{ ok = $false; error = "duplicate packet id: $id" } 2 }
    $seenIds[$id] = $true

    $engine = $(if ($raw.engine) { [string]$raw.engine } else { $defaultEngine })
    if ($engine -notin @('codex', 'agy', 'claude')) {
        Write-Json @{ ok = $false; error = "packet ${id}: unsupported engine '$engine'" } 2
    }

    $role = $(if ($raw.role) { [string]$raw.role } else { 'dev' })
    $prompt = [string]$raw.promptFile
    if (-not $prompt -or -not (Test-Path $prompt)) {
        Write-Json @{ ok = $false; error = "packet ${id}: promptFile not found: $prompt" } 2
    }
    $prompt = (Resolve-Path -LiteralPath $prompt).Path

    $schema = $null
    if ($raw.schemaFile) {
        if (-not (Test-Path $raw.schemaFile)) { Write-Json @{ ok = $false; error = "packet ${id}: schemaFile not found: $($raw.schemaFile)" } 2 }
        $schema = (Resolve-Path -LiteralPath $raw.schemaFile).Path
    }

    $pRepo = $(if ($raw.repoRoot) { (Resolve-Path -LiteralPath $raw.repoRoot).Path } else { $repoRootDefault })

    $outDir = [string]$raw.outDir
    if (-not $outDir) {
        if ($role -in @('review', 'design')) { $outDir = Join-Path (Join-Path $SealedRoot $fleetId) $id }
        else { $outDir = Join-Path $workDir $id }
    }
    if (-not (Test-Path $outDir)) { New-Item -ItemType Directory -Force -Path $outDir | Out-Null }
    $outDir = (Resolve-Path -LiteralPath $outDir).Path
    $dirKey = $outDir.ToLowerInvariant()
    if ($seenDirs.ContainsKey($dirKey)) { Write-Json @{ ok = $false; error = "packets $($seenDirs[$dirKey]) and $id share outDir $outDir" } 2 }
    $seenDirs[$dirKey] = $id

    $access = $(if ($raw.access) { [string]$raw.access } else { 'auto' })
    if ($access -notin @('auto', 'sandbox-ro', 'prompt-ro', 'write')) {
        Write-Json @{ ok = $false; error = "packet ${id}: bad access '$access'" } 2
    }
    if ([bool]$raw.allowWrite -and $access -notin @('auto', 'write')) {
        Write-Json @{ ok = $false; error = "packet ${id}: allowWrite conflicts with access '$access'" } 2
    }

    $difficulty = $(if ($raw.difficulty) { [string]$raw.difficulty } else { 'high' })
    $tier = $(if ($raw.tier) { [string]$raw.tier } else { 'auto' })
    $effort = $(if ($raw.effort) { [string]$raw.effort } else { 'high' })
    $model = $(if ($raw.model) { [string]$raw.model } else { 'auto' })
    $addDirs = @()
    if ($raw.addDirs) { $addDirs = @($raw.addDirs | ForEach-Object { [string]$_ }) }

    # Independent review / design must stay on a pure single Gemini model: orchestrator pools and
    # non-Gemini slugs resolve planner / executor per account and may leave the vendor.
    if ($engine -eq 'agy' -and $role -in @('review', 'design') -and $model -ne 'auto' -and
        $model -notmatch '^gemini-[0-9.]+-(neon|carbon|hydrogen)-(low|medium|high|xhigh)$') {
        Write-Json @{ ok = $false; error = "packet ${id}: role '$role' on agy requires a pure gemini model, got '$model'" } 2
    }

    $outExt = $(if ($schema) { 'out.json' } else { 'out.md' })

    $packets += [ordered]@{
        id         = $id
        engine     = $engine
        role       = $role
        promptFile = $prompt
        schemaFile = $schema
        repoRoot   = $pRepo
        allowWrite = [bool]$raw.allowWrite
        access     = $access
        difficulty = $difficulty
        tier       = $tier
        effort     = $effort
        model      = $model
        addDirs    = $addDirs
        keepHooks  = [bool]$raw.keepHooks
        resumeId   = $(if ($raw.resumeId) { [string]$raw.resumeId } else { '' })
        conversationId = $null
        timeoutSec = $(if ($raw.timeoutSec) { [int]$raw.timeoutSec } else { 3600 })
        outDir     = $outDir
        outFile    = (Join-Path $outDir $outExt)
        statusFile = (Join-Path $outDir 'status.json')
        childErr   = (Join-Path $outDir 'child.err.log')
        state      = 'pending'
        procId     = $null
        exit       = $null
        ok         = $null
        error      = $null
        elapsed_s  = $null
        startedAt  = $null
        endedAt    = $null
    }
}

$fleet = [ordered]@{
    fleetId     = $fleetId
    fleetFile   = $fleetFilePath
    manifest    = (Resolve-Path -LiteralPath $Manifest).Path
    workDir     = $workDir
    sealedRoot  = $SealedRoot
    maxParallel = $MaxParallel
    startedAt   = (Get-Date).ToString('o')
    packets     = $packets
}
Save-Fleet $fleet $fleetFilePath

$sw = [Diagnostics.Stopwatch]::StartNew()

function Start-Packet {
    param($P)
    $childArgs = @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass',
        '-File', ('"' + $agentScript + '"'),
        '-Engine', $P.engine,
        '-PromptFile', ('"' + $P.promptFile + '"'),
        '-OutFile', ('"' + $P.outFile + '"'),
        '-RepoRoot', ('"' + $P.repoRoot + '"'),
        '-Difficulty', $P.difficulty,
        '-Tier', $P.tier,
        '-Effort', $P.effort,
        '-Model', ('"' + $P.model + '"'),
        '-Label', ('"' + $P.id + '"'),
        '-TimeoutSec', $P.timeoutSec
    )
    if ($P.schemaFile) { $childArgs += @('-SchemaFile', ('"' + $P.schemaFile + '"')) }
    if ($P.access -and $P.access -ne 'auto') { $childArgs += @('-Access', $P.access) }
    elseif ($P.allowWrite) { $childArgs += '-AllowWrite' }
    if ($P.addDirs -and @($P.addDirs).Count -gt 0) {
        # `powershell -File` cannot bind an array, so the directories travel as
        # one '|'-joined argument that engine-agent.ps1 splits again.
        $childArgs += @('-AddDirs', ('"' + (@($P.addDirs) -join '|') + '"'))
    }
    if ($P.keepHooks) { $childArgs += '-KeepHooks' }
    if ($P.resumeId) { $childArgs += @('-ResumeId', ('"' + $P.resumeId + '"')) }
    if ($Hidden) { $childArgs += '-Hidden' }
    if ($NoFast) { $childArgs += '-NoFast' }

    $proc = Start-Process -FilePath 'powershell.exe' -ArgumentList $childArgs `
        -RedirectStandardOutput $P.statusFile `
        -RedirectStandardError $P.childErr `
        -WindowStyle Hidden -PassThru
    $P.procId = $proc.Id
    $P.state = 'running'
    $P.startedAt = (Get-Date).ToString('o')
}

function Complete-Packet {
    param($P)
    $st = Read-ChildStatus $P.statusFile
    $P.endedAt = (Get-Date).ToString('o')
    if ($st) {
        $P.ok = [bool]$st.ok
        $P.model = $st.model
        if ($st.tier) { $P.tier = $st.tier }
        if ($st.effort) { $P.effort = $st.effort }
        $P.exit = $st.exit_code
        $P.error = $st.error
        $P.elapsed_s = $st.elapsed_s
        if ($st.conversation_id) { $P.conversationId = [string]$st.conversation_id }
        $P.state = $(if ($st.ok) { 'done' } else { 'failed' })
    } else {
        $tail = ''
        if (Test-Path $P.childErr) { $tail = ((Get-Content $P.childErr -Tail 10 -ErrorAction SilentlyContinue) -join ' | ') }
        $P.ok = $false
        $P.state = 'failed'
        $P.error = "child produced no status JSON. stderr tail: $tail"
    }
}

while ($true) {
    $changed = $false
    foreach ($p in $fleet.packets) {
        if ($p.state -eq 'running' -and -not (Test-Alive $p.procId)) {
            Complete-Packet $p
            $changed = $true
        }
    }

    $running = @($fleet.packets | Where-Object { $_.state -eq 'running' }).Count
    foreach ($p in $fleet.packets) {
        if ($running -ge $MaxParallel) { break }
        if ($p.state -eq 'pending') {
            Start-Packet $p
            $running++
            $changed = $true
        }
    }

    if ($changed) { Save-Fleet $fleet $fleetFilePath }

    $left = @($fleet.packets | Where-Object { $_.state -in @('pending', 'running') }).Count
    if ($left -eq 0) { break }
    Start-Sleep -Milliseconds $PollMs
}

$sw.Stop()
$fleet.endedAt = (Get-Date).ToString('o')
$fleet.elapsed_s = [int]$sw.Elapsed.TotalSeconds
Save-Fleet $fleet $fleetFilePath

$summary = Get-Summary $fleet
$summary.elapsed_s = [int]$sw.Elapsed.TotalSeconds
Write-Json $summary $(if ($summary.failed -gt 0) { 1 } else { 0 })
