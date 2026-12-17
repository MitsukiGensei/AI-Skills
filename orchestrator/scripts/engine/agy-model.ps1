#requires -Version 5.1
<#
.SYNOPSIS
    Resolve agy.exe and pure Gemini models (neon vs carbon + effort suffix) for Antigravity CLI.

.DESCRIPTION
    Filters `agy models` strictly to pure Gemini models (^gemini-<ver>-(neon|carbon|hydrogen)-(low|medium|high|xhigh)$)
    so Antigravity never silently dispatches Claude or orchestrator models when acting as an independent
    cross-vendor reviewer or worker. Pure ASCII for PS 5.1 compatibility.
#>

function Resolve-AgyExe {
    $candidates = New-Object System.Collections.Generic.List[string]

    $onPath = Get-Command agy -ErrorAction SilentlyContinue
    if ($onPath) { $candidates.Add($onPath.Source) }

    foreach ($p in @(
            (Join-Path $env:LOCALAPPDATA 'agy\bin\agy.exe'),
            (Join-Path $env:LOCALAPPDATA 'Programs\agy\bin\agy.exe')
        )) {
        if (Test-Path $p) { $candidates.Add($p) }
    }

    $best = $null; $bestVer = $null
    foreach ($c in ($candidates | Where-Object { $_ -like '*.exe' } | Sort-Object -Unique)) {
        $p = $null
        try {
            $psi = New-Object System.Diagnostics.ProcessStartInfo
            $psi.FileName = $c
            $psi.Arguments = '--version'
            $psi.UseShellExecute = $false
            $psi.CreateNoWindow = $true
            $psi.RedirectStandardOutput = $true
            $psi.RedirectStandardError = $true
            $p = [System.Diagnostics.Process]::Start($psi)
            $out = $p.StandardOutput.ReadToEnd()
            $null = $p.StandardError.ReadToEnd()
            $p.WaitForExit(10000) | Out-Null
            if ($p.ExitCode -ne 0) { continue }
            $m = [regex]::Match($out, '(\d+)\.(\d+)\.(\d+)')
            if (-not $m.Success) { continue }
            $v = [version]::new([int]$m.Groups[1].Value, [int]$m.Groups[2].Value, [int]$m.Groups[3].Value)
            if (-not $bestVer -or $v -gt $bestVer) { $bestVer = $v; $best = $c }
        } catch {
        } finally {
            if ($p) { $p.Dispose() }
        }
    }
    return @{ Path = $best; Version = $bestVer }
}

function Get-AgyCatalog {
    param([string]$Exe, [int]$TimeoutSec = 20)

    if (-not ($Exe -and $Exe -like '*.exe' -and (Test-Path -LiteralPath $Exe))) {
        return @{ Models = @(); Source = 'none'; Error = 'agy.exe not found' }
    }

    $p = $null
    try {
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $Exe
        $psi.Arguments = 'models'
        $psi.UseShellExecute = $false
        $psi.CreateNoWindow = $true
        $psi.RedirectStandardOutput = $true
        $psi.RedirectStandardError = $true
        $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
        $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
        $p = [System.Diagnostics.Process]::Start($psi)
        $outTask = $p.StandardOutput.ReadToEndAsync()
        $errTask = $p.StandardError.ReadToEndAsync()
        if (-not $p.WaitForExit($TimeoutSec * 1000)) {
            try { $p.Kill() } catch { }
            return @{ Models = @(); Source = 'none'; Error = "agy models timed out after ${TimeoutSec}s" }
        }
        $p.WaitForExit()
        $stdout = $outTask.Result
        $stderr = $errTask.Result
        if ($p.ExitCode -ne 0) {
            return @{ Models = @(); Source = 'none'; Error = "agy models exited $($p.ExitCode): $stderr" }
        }

        $models = @()
        foreach ($rawLine in ($stdout -split "`r?`n")) {
            $line = $rawLine.Trim()
            if (-not $line -or $line -like 'Fetching available models*') { continue }
            $parts = $line -split "`t", 2
            $slug = $parts[0].Trim()
            if (-not $slug) { continue }
            $display = $(if ($parts.Count -gt 1) { $parts[1].Trim() } else { $slug })
            $models += @{ slug = $slug; display = $display }
        }
        return @{ Models = $models; Source = 'agy models'; Error = $null }
    } catch {
        return @{ Models = @(); Source = 'none'; Error = $_.Exception.Message }
    } finally {
        if ($p) { $p.Dispose() }
    }
}

function Resolve-AgyModel {
    param(
        [string]$Requested = 'auto',
        [ValidateSet('auto', 'neon', 'carbon', 'hydrogen')][string]$Tier = 'auto',
        [ValidateSet('trivial', 'low', 'medium', 'high')][string]$Difficulty = 'high',
        [ValidateSet('low', 'medium', 'high', 'xhigh', 'max', 'ultra')][string]$Effort = 'high',
        $Catalog
    )

    $normEffort = $Effort
    # trivial packets (run a command, collect logs, liveness probe) always take the cheapest depth.
    if ($Difficulty -eq 'trivial') { $normEffort = 'low' }
    if ($normEffort -in @('max', 'ultra')) { $normEffort = 'xhigh' }

    if ($Requested -and $Requested -ne 'auto') {
        $m = [regex]::Match($Requested, '^gemini-[0-9.]+-(neon|carbon|hydrogen)-(low|medium|high|xhigh)$')
        return @{
            Model           = $Requested
            Tier            = $(if ($m.Success) { $m.Groups[1].Value } else { 'explicit' })
            Effort          = $(if ($m.Success) { $m.Groups[2].Value } else { $normEffort })
            Source          = 'explicit -Model'
            Note            = $null
            HasEffortSuffix = ($Requested -match '-(low|medium|high|xhigh)$')
        }
    }

    if ($env:AGY_FLAGSHIP_MODEL -and $env:AGY_FLAGSHIP_MODEL.Trim()) {
        $envSlug = $env:AGY_FLAGSHIP_MODEL.Trim()
        $m = [regex]::Match($envSlug, '^gemini-[0-9.]+-(neon|carbon|hydrogen)-(low|medium|high|xhigh)$')
        return @{
            Model           = $envSlug
            Tier            = $(if ($m.Success) { $m.Groups[1].Value } else { 'env' })
            Effort          = $(if ($m.Success) { $m.Groups[2].Value } else { $normEffort })
            Source          = 'env AGY_FLAGSHIP_MODEL'
            Note            = $null
            HasEffortSuffix = ($envSlug -match '-(low|medium|high|xhigh)$')
        }
    }

    $wantedTier = $Tier
    if ($wantedTier -eq 'auto') {
        # trivial -> hydrogen (cheapest pure-Gemini tier; verified to call tools 2026-12-11), falls back to carbon
        $wantedTier = $(if ($Difficulty -eq 'high') { 'neon' } elseif ($Difficulty -eq 'trivial') { 'hydrogen' } else { 'carbon' })
    }

    $parsed = @()
    if ($Catalog -and $Catalog.Models) {
        foreach ($entry in $Catalog.Models) {
            $slug = [string]$entry.slug
            $mm = [regex]::Match($slug, '^gemini-(\d+(?:\.\d+){0,2})-(neon|carbon|hydrogen)-(low|medium|high|xhigh)$')
            if (-not $mm.Success) { continue }
            $vs = $mm.Groups[1].Value
            if ($vs -notmatch '\.') { $vs += '.0' }
            $parsed += @{
                slug   = $slug
                ver    = [version]$vs
                tier   = $mm.Groups[2].Value
                effort = $mm.Groups[3].Value
            }
        }
    }

    if ($parsed.Count -eq 0) {
        $fb = "gemini-4-$wantedTier-high"
        return @{
            Model           = $fb
            Tier            = $wantedTier
            Effort          = 'high'
            Source          = 'built-in fallback'
            Note            = "no pure gemini neon/carbon models in agy catalog (source: $($Catalog.Source)); used fallback $fb"
            HasEffortSuffix = $true
        }
    }

    $tierPool = @($parsed | Where-Object { $_.tier -eq $wantedTier })
    $note = $null
    $effectiveTier = $wantedTier
    if ($tierPool.Count -eq 0) {
        $effectiveTier = $(if ($wantedTier -eq 'carbon') { 'neon' } else { 'carbon' })
        $tierPool = @($parsed | Where-Object { $_.tier -eq $effectiveTier })
        $note = "no $wantedTier tier models in agy catalog; fell back to $effectiveTier"
    }

    $topVer = ($tierPool | Sort-Object -Property @{ Expression = { $_.ver }; Descending = $true } | Select-Object -First 1).ver
    $verPool = @($tierPool | Where-Object { $_.ver -eq $topVer })

    $ladderAll = @('xhigh', 'high', 'medium', 'low')
    $idx = [Array]::IndexOf($ladderAll, $normEffort)
    if ($idx -lt 0) { $idx = 1 }
    $searchOrder = @($ladderAll[$idx..($ladderAll.Length - 1)]) + @('high', 'xhigh', 'medium', 'low')

    $picked = $null
    foreach ($ef in $searchOrder) {
        $hit = $verPool | Where-Object { $_.effort -eq $ef } | Select-Object -First 1
        if ($hit) { $picked = $hit; break }
    }
    if (-not $picked) { $picked = $verPool[0] }

    if ($picked.effort -ne $normEffort) {
        $msg = "requested effort '$normEffort' unavailable for $effectiveTier; resolved to '$($picked.effort)'"
        $note = $(if ($note) { "$note; $msg" } else { $msg })
    }

    return @{
        Model           = $picked.slug
        Tier            = $picked.tier
        Effort          = $picked.effort
        Source          = "$($Catalog.Source): newest $effectiveTier tier"
        Note            = $note
        HasEffortSuffix = $true
    }
}
