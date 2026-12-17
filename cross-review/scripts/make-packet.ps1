#requires -Version 5.1
<#
.SYNOPSIS
    Build the shared review packet both reviewers will read.

.DESCRIPTION
    Resolves what to review (explicit paths > explicit ref > git working tree >
    P4 opened files), writes a single `packet.md` containing the file list and
    the unified diff, and creates the run directory that holds every artifact
    of one cross-review run.

    Both reviewers MUST be handed this exact same packet — that is what makes
    the two reports comparable.

    Prints one line of JSON status on stdout.

.EXAMPLE
    .\make-packet.ps1 -RepoRoot H:\repo
    .\make-packet.ps1 -RepoRoot H:\repo -Ref main
    .\make-packet.ps1 -RepoRoot H:\repo -Paths src\a.lua,src\b.cs
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$RepoRoot,

    # Explicit files to review. Wins over every other source.
    [string[]]$Paths,

    # Git ref to diff against, e.g. 'HEAD~1', 'main', 'origin/main'.
    [string]$Ref,

    # Force a source instead of auto-detecting.
    [ValidateSet('auto', 'git', 'p4', 'paths')][string]$Source = 'auto',

    # Where run artifacts go. Defaults to %TEMP%\cross-review\<timestamp>.
    [string]$RunDir,

    # Diff bytes past which the packet gets truncated (reviewers choke and the
    # two sides stop seeing the same thing if it silently overflows).
    [int]$MaxDiffBytes = 400000
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Off

function Write-Status {
    param([hashtable]$Data, [int]$ExitCode)
    ($Data | ConvertTo-Json -Depth 5 -Compress)
    exit $ExitCode
}

# PS 5.1 wraps a native exe's stderr lines in ErrorRecords, which under
# `$ErrorActionPreference = 'Stop'` turns a harmless `git` warning (e.g. the
# CRLF notice) into a terminating error. Merge both streams, drop the
# ErrorRecords, and judge success by exit code only.
function Invoke-Cli {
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

function Write-Utf8NoBom {
    param([string]$Path, [string]$Text)
    [System.IO.File]::WriteAllText($Path, $Text, (New-Object System.Text.UTF8Encoding($false)))
}

if (-not (Test-Path $RepoRoot)) { Write-Status @{ ok = $false; error = "RepoRoot not found: $RepoRoot" } 2 }
$RepoRoot = (Resolve-Path $RepoRoot).Path

if (-not $RunDir) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $RunDir = Join-Path $env:TEMP "cross-review\$stamp"
}
New-Item -ItemType Directory -Force -Path $RunDir | Out-Null

Push-Location $RepoRoot
try {
    $files = @()
    $diff = ''
    $usedSource = $Source

    # --- explicit paths ------------------------------------------------------
    if ($Paths -and $Paths.Count -gt 0) {
        $usedSource = 'paths'
        $files = @($Paths)
        $chunks = @()
        foreach ($p in $Paths) {
            $r = Invoke-Cli git @('diff', '--no-color', '--', $p)
            if ($r.Code -eq 0 -and $r.Out.Count -gt 0) {
                $chunks += ($r.Out -join "`n")
            } else {
                # untracked / non-git / unchanged: hand over the whole file
                $full = Join-Path $RepoRoot $p
                if (Test-Path $full) {
                    $body = Get-Content $full -Raw -Encoding UTF8
                    $chunks += "### FULL FILE: $p`n``````" + "`n" + $body + "`n``````"
                } else {
                    $chunks += "### MISSING: $p (path does not exist)"
                }
            }
        }
        $diff = $chunks -join "`n`n"
    }

    # --- git -----------------------------------------------------------------
    if (-not $diff -and $usedSource -in @('auto', 'git')) {
        $probe = Invoke-Cli git @('rev-parse', '--show-toplevel')
        if ($probe.Code -eq 0) {
            if ($Ref) {
                $files = (Invoke-Cli git @('diff', '--no-color', '--name-only', $Ref)).Out
                $diff = ((Invoke-Cli git @('diff', '--no-color', $Ref)).Out) -join "`n"
            } else {
                $files = (Invoke-Cli git @('diff', '--no-color', '--name-only', 'HEAD')).Out
                $diff = ((Invoke-Cli git @('diff', '--no-color', 'HEAD')).Out) -join "`n"

                # untracked files are invisible to `git diff HEAD`
                $untracked = (Invoke-Cli git @('ls-files', '--others', '--exclude-standard')).Out
                foreach ($u in $untracked) {
                    $files += $u
                    $full = Join-Path $RepoRoot $u
                    if (Test-Path $full) {
                        $body = Get-Content $full -Raw -Encoding UTF8
                        $diff += "`n`n### NEW UNTRACKED FILE: $u`n``````" + "`n" + $body + "`n``````"
                    }
                }
            }
            if ($diff) { $usedSource = 'git' }
        }
    }

    # --- perforce ------------------------------------------------------------
    if (-not $diff -and $usedSource -in @('auto', 'p4')) {
        $p4r = Invoke-Cli p4 @('-F', '%clientFile%', 'opened')
        $opened = $p4r.Out
        if ($p4r.Code -eq 0 -and $opened.Count -gt 0) {
            $usedSource = 'p4'
            $chunks = @()
            foreach ($cf in $opened) {
                if (-not $cf) { continue }
                $rel = $cf
                if ($cf.ToLower().StartsWith($RepoRoot.ToLower())) {
                    $rel = $cf.Substring($RepoRoot.Length).TrimStart('\', '/')
                }
                $files += $rel
                $d = (Invoke-Cli p4 @('diff', '-du', $cf)).Out
                if ($d.Count -gt 0 -and ($d -join '').Trim()) {
                    $chunks += ($d -join "`n")
                } elseif (Test-Path $cf) {
                    # p4 add / branch: no diff, hand over the whole file
                    $body = Get-Content $cf -Raw -Encoding UTF8
                    $chunks += "### FULL FILE (p4 added): $rel`n``````" + "`n" + $body + "`n``````"
                }
            }
            $diff = $chunks -join "`n`n"
        }
    }

    if (-not $diff -or -not $diff.Trim()) {
        Write-Status @{
            ok      = $false
            run_dir = $RunDir
            source  = $usedSource
            error   = 'no changes found (git working tree clean, no p4 opened files, no -Paths/-Ref given)'
        } 3
    }

    $truncated = $false
    $bytes = [System.Text.Encoding]::UTF8.GetByteCount($diff)
    if ($bytes -gt $MaxDiffBytes) {
        $truncated = $true
        $diff = $diff.Substring(0, [Math]::Min($diff.Length, $MaxDiffBytes)) +
        "`n`n... [DIFF TRUNCATED at $MaxDiffBytes bytes — review the listed files directly in the repo for the remainder] ..."
    }

    $files = @($files | Where-Object { $_ } | Sort-Object -Unique)

    $sb = New-Object System.Text.StringBuilder
    [void]$sb.AppendLine('# Review Packet')
    [void]$sb.AppendLine()
    [void]$sb.AppendLine("- repo root: ``$RepoRoot``")
    [void]$sb.AppendLine("- change source: ``$usedSource``" + $(if ($Ref) { " (ref: ``$Ref``)" } else { '' }))
    [void]$sb.AppendLine("- files changed: $($files.Count)")
    if ($truncated) { [void]$sb.AppendLine('- **WARNING: diff truncated** — read the files in the repo for the full picture.') }
    [void]$sb.AppendLine()
    [void]$sb.AppendLine('## Changed files')
    [void]$sb.AppendLine()
    foreach ($f in $files) { [void]$sb.AppendLine("- $f") }
    [void]$sb.AppendLine()
    [void]$sb.AppendLine('## Unified diff')
    [void]$sb.AppendLine()
    [void]$sb.AppendLine('```diff')
    [void]$sb.AppendLine($diff)
    [void]$sb.AppendLine('```')

    $packet = Join-Path $RunDir 'packet.md'
    Write-Utf8NoBom -Path $packet -Text $sb.ToString()

    Write-Status @{
        ok          = $true
        run_dir     = $RunDir
        repo_root   = $RepoRoot
        packet      = $packet
        source      = $usedSource
        file_count  = $files.Count
        diff_bytes  = $bytes
        truncated   = $truncated
    } 0
} finally {
    Pop-Location
}
