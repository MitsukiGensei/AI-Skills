#requires -Version 5.1
<#
.SYNOPSIS
    Resolve claude.exe and model/effort defaults for Claude Code CLI external runs.

.DESCRIPTION
    Avoids .ps1/.cmd npm shims so ProcessStartInfo launches the native claude.exe
    directly without quote mangling. Pure ASCII for PS 5.1 compatibility.
#>

function Resolve-ClaudeExe {
    $candidates = New-Object System.Collections.Generic.List[string]

    $npmExe = Join-Path $env:APPDATA 'npm\node_modules\@anthropic-ai\claude-code\bin\claude.exe'
    if (Test-Path $npmExe) { $candidates.Add($npmExe) }

    $localBin = Join-Path $env:USERPROFILE '.local\bin\claude.exe'
    if (Test-Path $localBin) { $candidates.Add($localBin) }

    foreach ($root in @(
            (Join-Path $env:LOCALAPPDATA 'Claude'),
            (Join-Path $env:LOCALAPPDATA 'Programs\Claude')
        )) {
        if (Test-Path $root) {
            Get-ChildItem -Path $root -Recurse -Filter 'claude.exe' -ErrorAction SilentlyContinue |
                ForEach-Object { $candidates.Add($_.FullName) }
        }
    }

    $onPath = Get-Command claude -ErrorAction SilentlyContinue
    if ($onPath -and $onPath.Source -like '*.exe') { $candidates.Add($onPath.Source) }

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

function Resolve-ClaudeModel {
    param(
        [string]$Requested = 'auto',
        [ValidateSet('trivial', 'low', 'medium', 'high')][string]$Difficulty = 'high',
        [ValidateSet('low', 'medium', 'high', 'xhigh', 'max', 'ultra')][string]$Effort = 'high'
    )

    $useEffort = $Effort
    if ($useEffort -eq 'ultra') { $useEffort = 'max' }

    if ($Requested -and $Requested -ne 'auto') {
        return @{
            Model  = $Requested
            Effort = $useEffort
            Source = 'explicit -Model'
            Note   = $null
        }
    }

    if ($env:CLAUDE_FLAGSHIP_MODEL -and $env:CLAUDE_FLAGSHIP_MODEL.Trim()) {
        return @{
            Model  = $env:CLAUDE_FLAGSHIP_MODEL.Trim()
            Effort = $useEffort
            Source = 'env CLAUDE_FLAGSHIP_MODEL'
            Note   = $null
        }
    }

    $pick = $(if ($Difficulty -eq 'trivial') { 'haiku' } elseif ($Difficulty -eq 'low') { 'sonnet' } else { 'opus' })
    return @{
        Model  = $pick
        Effort = $useEffort
        Source = "difficulty=$Difficulty alias"
        Note   = $null
    }
}
