#requires -Version 5.1
<#
.SYNOPSIS
    Resolve the newest codex.exe and the newest GPT flagship model for Codex CLI.

.DESCRIPTION
    Shared by _engine\engine-agent.ps1 and _engine\engine-probe.ps1 (and dot-sourced
    by cross-review / orchestrator shims). Pure ASCII so Windows PowerShell 5.1 never
    mangles source text under the ANSI codepage.
#>

$CodexFlagshipTier = 'astra'
$CodexFlagshipFallback = 'gpt-6.2-astra'

function Invoke-CodexProbeCli {
    param([string]$Exe, [string[]]$CliArgs)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $raw = & $Exe @CliArgs 2>&1
        $out = @($raw | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] } | ForEach-Object { [string]$_ })
        return @{ Code = $LASTEXITCODE; Out = $out }
    } catch {
        return @{ Code = -1; Out = @() }
    } finally {
        $ErrorActionPreference = $prev
    }
}

function Resolve-CodexExe {
    $candidates = New-Object System.Collections.Generic.List[string]

    $onPath = Get-Command codex -ErrorAction SilentlyContinue
    if ($onPath) { $candidates.Add($onPath.Source) }

    foreach ($root in @(
            (Join-Path $env:LOCALAPPDATA 'OpenAI\Codex\bin'),
            (Join-Path $env:LOCALAPPDATA 'Programs\OpenAI\Codex\bin'),
            (Join-Path $env:APPDATA 'npm\node_modules\@openai\codex')
        )) {
        if (Test-Path $root) {
            Get-ChildItem -Path $root -Recurse -Filter 'codex.exe' -ErrorAction SilentlyContinue |
                ForEach-Object { $candidates.Add($_.FullName) }
        }
    }

    $best = $null; $bestVer = $null
    foreach ($c in ($candidates | Where-Object { $_ -like '*.exe' } | Sort-Object -Unique)) {
        $r = Invoke-CodexProbeCli $c @('--version')
        if ($r.Code -ne 0 -or $r.Out.Count -eq 0) { continue }
        $m = [regex]::Match(($r.Out -join ' '), '(\d+)\.(\d+)\.(\d+)')
        if (-not $m.Success) { continue }
        $v = [version]::new([int]$m.Groups[1].Value, [int]$m.Groups[2].Value, [int]$m.Groups[3].Value)
        if (-not $bestVer -or $v -gt $bestVer) { $bestVer = $v; $best = $c }
    }
    return @{ Path = $best; Version = $bestVer }
}

function Get-CodexCatalog {
    param([string]$Exe, [int]$TimeoutSec = 20)

    if ($Exe -and $Exe -like '*.exe' -and (Test-Path -LiteralPath $Exe)) {
        $p = $null
        try {
            $psi = New-Object System.Diagnostics.ProcessStartInfo
            $psi.FileName = $Exe
            $psi.Arguments = 'debug models'
            $psi.UseShellExecute = $false
            $psi.CreateNoWindow = $true
            $psi.RedirectStandardOutput = $true
            $psi.RedirectStandardError = $true
            $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
            $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8
            $p = [System.Diagnostics.Process]::Start($psi)
            $outTask = $p.StandardOutput.ReadToEndAsync()
            $errTask = $p.StandardError.ReadToEndAsync()
            if ($p.WaitForExit($TimeoutSec * 1000)) {
                $p.WaitForExit()
                if ($p.ExitCode -eq 0) {
                    $json = $outTask.Result | ConvertFrom-Json
                    if ($json.models) { return @{ Models = @($json.models); Source = 'codex debug models' } }
                }
            } else {
                try { $p.Kill() } catch { }
            }
        } catch {
        } finally {
            if ($p) { $p.Dispose() }
        }
    }

    $codexHome = $(if ($env:CODEX_HOME -and (Test-Path $env:CODEX_HOME)) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' })
    $cache = Join-Path $codexHome 'models_cache.json'
    if (Test-Path $cache) {
        try {
            $json = [System.IO.File]::ReadAllText($cache, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
            if ($json.models) { return @{ Models = @($json.models); Source = 'models_cache.json' } }
        } catch { }
    }
    return @{ Models = @(); Source = 'none' }
}

function Resolve-CodexModel {
    param([string]$Requested, $Catalog, [string]$Difficulty = 'high')

    if ($Requested -and $Requested -ne 'auto') {
        return @{ Model = $Requested; Source = 'explicit -Model'; Note = $null }
    }
    # Complexity routing: trivial / low -> newest sol tier, probe -> newest luna tier,
    # medium / high -> flagship (logic below). Falls through to the flagship when
    # the catalog has no model of the wanted tier.
    $wantTier = $null
    # luna cannot call tools in codex exec (verified 2026-12-11: fabricated / refused file reads),
    # so it is used only for the no-tool login probe; trivial packets share the sol tier.
    if ($Difficulty -eq 'probe') { $wantTier = 'luna' } elseif ($Difficulty -eq 'trivial' -or $Difficulty -eq 'low') { $wantTier = 'sol' }
    if ($wantTier) {
        $lowBest = $null; $lowVer = $null
        foreach ($m in @($Catalog.Models | Where-Object { $_.slug -and $_.supported_in_api -eq $true -and $_.visibility -eq 'list' })) {
            $mm = [regex]::Match([string]$m.slug, '^gpt-(\d+(?:\.\d+){0,3})-' + $wantTier + '$')
            if (-not $mm.Success) { continue }
            $vs = $mm.Groups[1].Value
            if ($vs -notmatch '\.') { $vs += '.0' }
            $v = [version]$vs
            if (-not $lowVer -or $v -gt $lowVer) { $lowVer = $v; $lowBest = [string]$m.slug }
        }
        if ($lowBest) {
            return @{ Model = $lowBest; Source = "$($Catalog.Source): newest $wantTier tier (difficulty=$Difficulty)"; Note = $null }
        }
    }
    if ($env:CODEX_FLAGSHIP_MODEL -and $env:CODEX_FLAGSHIP_MODEL.Trim()) {
        return @{ Model = $env:CODEX_FLAGSHIP_MODEL.Trim(); Source = 'env CODEX_FLAGSHIP_MODEL'; Note = $null }
    }

    $listed = @($Catalog.Models | Where-Object { $_.slug -and $_.supported_in_api -eq $true -and $_.visibility -eq 'list' })
    $byLabel = @($listed | Where-Object { "$($_.description)" -match '(?i)\bmost capable\b' })

    $tierBest = $null; $tierVer = $null
    $tierPattern = '^gpt-(\d+(?:\.\d+){0,3})-' + [regex]::Escape($CodexFlagshipTier) + '$'
    foreach ($m in $listed) {
        $mm = [regex]::Match([string]$m.slug, $tierPattern)
        if (-not $mm.Success) { continue }
        $vs = $mm.Groups[1].Value
        if ($vs -notmatch '\.') { $vs += '.0' }
        $v = [version]$vs
        if (-not $tierVer -or $v -gt $tierVer) { $tierVer = $v; $tierBest = [string]$m.slug }
    }

    if ($byLabel.Count -eq 1) {
        $pick = [string]$byLabel[0].slug
        $note = $null
        if ($tierBest -and $tierBest -ne $pick) {
            $note = "catalog labels $pick as most capable, while the newest $CodexFlagshipTier-tier model is $tierBest; used $pick"
        }
        return @{ Model = $pick; Source = "$($Catalog.Source): most-capable label"; Note = $note }
    }
    if ($tierBest) {
        $note = $null
        if ($byLabel.Count -gt 1) {
            $note = "catalog labels several models as most capable ($((($byLabel | ForEach-Object { $_.slug }) -join ', '))); used the newest $CodexFlagshipTier-tier model"
        }
        return @{ Model = $tierBest; Source = "$($Catalog.Source): newest $CodexFlagshipTier tier"; Note = $note }
    }
    return @{
        Model  = $CodexFlagshipFallback
        Source = 'built-in fallback'
        Note   = "no flagship found in the model catalog (source: $($Catalog.Source)); used the built-in fallback, which may be outdated - check codex-model.ps1"
    }
}

function Resolve-CodexEffort {
    param($Catalog, [string]$Model, [string]$Wanted, [string[]]$Ladder)

    $entry = $Catalog.Models | Where-Object { $_.slug -eq $Model } | Select-Object -First 1
    if (-not $entry -or -not $entry.supported_reasoning_levels) { return $Wanted }

    $supported = @($entry.supported_reasoning_levels.effort)
    if ($supported -contains $Wanted) { return $Wanted }

    foreach ($level in $Ladder) {
        if ($supported -contains $level) { return $level }
    }
    return $Wanted
}
