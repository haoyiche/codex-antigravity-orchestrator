[CmdletBinding()]
param(
    [string]$TargetDir = (Join-Path $env:USERPROFILE '.codex\skills\dual-engine'),
    [string]$AgentsFile = (Join-Path $env:USERPROFILE '.codex\AGENTS.md'),
    [switch]$NoRules,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'

function Resolve-PhysicalPath {
    param([Parameter(Mandatory = $true)][string]$Path)

    $unresolved = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
    $full = [System.IO.Path]::GetFullPath($unresolved)
    $root = [System.IO.Path]::GetPathRoot($full).TrimEnd('\', '/')
    $tail = New-Object System.Collections.Generic.List[string]
    $probe = $full

    while ($probe -and ($probe.TrimEnd('\', '/') -ne $root) -and (-not (Test-Path -LiteralPath $probe))) {
        $leaf = Split-Path -Path $probe -Leaf
        $parent = Split-Path -Path $probe -Parent
        if (-not $leaf -or $parent -eq $probe) { break }
        $tail.Add($leaf)
        $probe = $parent
    }

    $resolvedBase = $probe
    if (Test-Path -LiteralPath $probe) {
        $item = Get-Item -LiteralPath $probe -Force
        if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
            if ($item.PSObject.Methods['ResolveLinkTarget']) {
                $targetObj = $item.ResolveLinkTarget($true)
                if ($targetObj) { $resolvedBase = $targetObj.FullName }
            } elseif ($item.Target) {
                $rawTarget = if ($item.Target -is [array]) { $item.Target[0] } else { $item.Target }
                if ($rawTarget) {
                    $resolvedBase = if ([System.IO.Path]::IsPathRooted($rawTarget)) {
                        [System.IO.Path]::GetFullPath($rawTarget)
                    } else {
                        [System.IO.Path]::GetFullPath((Join-Path (Split-Path -Path $probe -Parent) $rawTarget))
                    }
                }
            }
        } else {
            $resolvedBase = $item.FullName
        }
    }

    $combined = $resolvedBase
    for ($i = $tail.Count - 1; $i -ge 0; $i--) {
        $combined = Join-Path $combined $tail[$i]
    }
    return [System.IO.Path]::GetFullPath($combined).TrimEnd('\', '/')
}

function Upsert-FencedBlock {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$BlockContent
    )

    $startMarker = '<!-- codex-antigravity-orchestrator:start -->'
    $endMarker = '<!-- codex-antigravity-orchestrator:end -->'
    $utf8NoBom = [System.Text.UTF8Encoding]::new($false)
    $parentDir = Split-Path -Path $Path -Parent
    if ($parentDir -and -not (Test-Path -LiteralPath $parentDir)) {
        New-Item -ItemType Directory -Path $parentDir -Force | Out-Null
    }

    $normalizedBlock = $BlockContent.Trim()
    if (-not (Test-Path -LiteralPath $Path)) {
        [System.IO.File]::WriteAllText($Path, "$normalizedBlock`n", $utf8NoBom)
        return
    }

    $existing = [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8)
    $startIdx = $existing.IndexOf($startMarker, [System.StringComparison]::Ordinal)
    $endIdx = $existing.IndexOf($endMarker, [System.StringComparison]::Ordinal)

    if ($startIdx -ge 0 -and $endIdx -gt $startIdx) {
        $afterEnd = $endIdx + $endMarker.Length
        $before = $existing.Substring(0, $startIdx).TrimEnd("`r", "`n")
        $after = $existing.Substring($afterEnd).TrimStart("`r", "`n")
        $parts = @()
        if ($before) { $parts += $before }
        $parts += $normalizedBlock
        if ($after) { $parts += $after }
        $updated = ($parts -join "`n`n") + "`n"
    } else {
        $trimmed = $existing.TrimEnd("`r", "`n")
        $updated = if ($trimmed) { "$trimmed`n`n$normalizedBlock`n" } else { "$normalizedBlock`n" }
    }

    [System.IO.File]::WriteAllText($Path, $updated, $utf8NoBom)
}

$RepoRoot = Resolve-PhysicalPath -Path (Join-Path $PSScriptRoot '..')
$ResolvedTarget = Resolve-PhysicalPath -Path $TargetDir
$ResolvedAgents = Resolve-PhysicalPath -Path $AgentsFile
$DriveRoot = ([System.IO.Path]::GetPathRoot($ResolvedTarget)).TrimEnd('\', '/')

if ($ResolvedTarget -eq $DriveRoot) {
    Write-Error "Refusing to install to drive root: $ResolvedTarget"
    exit 1
}

if (
    $ResolvedTarget.Equals($RepoRoot, [System.StringComparison]::OrdinalIgnoreCase) -or
    $RepoRoot.StartsWith("$ResolvedTarget\", [System.StringComparison]::OrdinalIgnoreCase) -or
    $ResolvedTarget.StartsWith("$RepoRoot\", [System.StringComparison]::OrdinalIgnoreCase)
) {
    Write-Error "TargetDir ($ResolvedTarget) cannot overlap with or wrap the source repository ($RepoRoot)."
    exit 1
}

if (Test-Path -LiteralPath $ResolvedTarget) {
    if (-not $Force) {
        Write-Error "Target directory already exists: $ResolvedTarget`nRe-run with -Force to overwrite."
        exit 1
    }

    $existingItems = @(Get-ChildItem -LiteralPath $ResolvedTarget -Force -ErrorAction SilentlyContinue)
    if ($existingItems.Count -gt 0) {
        $markerPath = Join-Path $ResolvedTarget '.codex-antigravity-orchestrator.json'
        $isOwnedSkill = $false
        if (Test-Path -LiteralPath $markerPath) {
            try {
                $marker = Get-Content -LiteralPath $markerPath -Encoding UTF8 -Raw | ConvertFrom-Json
                if (
                    ($marker -is [pscustomobject]) -and
                    ($null -ne $marker.PSObject.Properties['name']) -and
                    ($marker.name -is [string]) -and
                    ($marker.name -ceq 'codex-antigravity-orchestrator')
                ) {
                    $isOwnedSkill = $true
                }
            } catch {
                $isOwnedSkill = $false
            }
        }
        if (-not $isOwnedSkill) {
            Write-Error "Refusing -Force overwrite because '$ResolvedTarget' is non-empty and does not belong to codex-antigravity-orchestrator."
            exit 1
        }
    }

    Remove-Item -LiteralPath $ResolvedTarget -Recurse -Force
}

$skillSrc = Join-Path $RepoRoot 'skills\dual-engine'
New-Item -ItemType Directory -Path $ResolvedTarget -Force | Out-Null
Get-ChildItem -LiteralPath $skillSrc -Force | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $ResolvedTarget $_.Name) -Recurse -Force
}
Get-ChildItem -LiteralPath $ResolvedTarget -Directory -Recurse -Filter '__pycache__' -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

$licenseSrc = Join-Path $RepoRoot 'LICENSE'
if (Test-Path -LiteralPath $licenseSrc) {
    Copy-Item -LiteralPath $licenseSrc -Destination (Join-Path $ResolvedTarget 'LICENSE') -Force
}

$utf8NoBom = [System.Text.UTF8Encoding]::new($false)
$markerJson = @{ name = 'codex-antigravity-orchestrator'; skill = 'dual-engine' } | ConvertTo-Json -Compress
[System.IO.File]::WriteAllText((Join-Path $ResolvedTarget '.codex-antigravity-orchestrator.json'), "$markerJson`n", $utf8NoBom)

$rulesInstalled = $false
if (-not $NoRules) {
    $rulesSrc = Join-Path $RepoRoot 'rules\AGENTS.md'
    if (Test-Path -LiteralPath $rulesSrc) {
        $blockText = [System.IO.File]::ReadAllText($rulesSrc, [System.Text.Encoding]::UTF8)
        Upsert-FencedBlock -Path $ResolvedAgents -BlockContent $blockText
        $rulesInstalled = $true
    }
}

$orchestratorPath = Join-Path $ResolvedTarget 'scripts\orchestrate.py'

Write-Output ''
Write-Output 'Installed codex-antigravity-orchestrator skill successfully.'
Write-Output "  TargetDir      : $ResolvedTarget"
Write-Output "  RulesInstalled : $rulesInstalled"
if ($rulesInstalled) {
    Write-Output "  AgentsFile     : $ResolvedAgents"
}
Write-Output ''
Write-Output 'Next step (verify available Antigravity/Gemini backends):'
Write-Output "  python `"$orchestratorPath`" preflight --json"
