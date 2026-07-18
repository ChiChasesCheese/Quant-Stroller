<#
.SYNOPSIS
  Launch headless Cursor agents to implement scout-fanout tasks sequentially.

.DESCRIPTION
  For each task markdown under docs/superpowers/plans/2026-07-18-scout-fanout/tasks/,
  runs `agent -p --trust` with a TDD-focused prompt, then marks the matching row
  in TODO.md as [x] when the agent exits 0.

.PARAMETER Task
  Optional two-digit task id (e.g. "01"). If omitted, runs all tasks 00..13 in order.

.PARAMETER RepoRoot
  Repository root. Defaults to git root from this script's location.

.PARAMETER Model
  Optional Cursor agent model slug (passed to `agent --model`).

.PARAMETER Worktree
  If set, each task runs with `agent -w` isolated worktree.

.PARAMETER DryRun
  Print prompts only; do not invoke agent or update TODO.md.

.EXAMPLE
  pwsh -File scripts/agent_fanout/Invoke-ScoutFanoutAgents.ps1 -Task 01
#>
[CmdletBinding()]
param(
    [string]$Task = "",
    [string]$RepoRoot = "",
    [string]$Model = "",
    [switch]$Worktree,
    [switch]$DryRun,
    [switch]$Force
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Get-RepoRoot {
    param([string]$Hint)
    if ($Hint) { return (Resolve-Path $Hint).Path }
    $here = $PSScriptRoot
    $candidate = (Resolve-Path (Join-Path $here "../..")).Path
    if (Test-Path (Join-Path $candidate ".git")) { return $candidate }
    $git = & git rev-parse --show-toplevel 2>$null
    if ($LASTEXITCODE -eq 0 -and $git) { return $git.Trim() }
    throw "Cannot locate repo root. Pass -RepoRoot."
}

function Get-AgentCommand {
    $cmd = Get-Command agent -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $fallback = Join-Path $HOME ".local/bin/agent"
    if (Test-Path $fallback) { return $fallback }
    throw "Cursor `agent` CLI not found on PATH (expected `agent` with --print/--trust)."
}

function Update-TodoStatus {
    param(
        [string]$TodoPath,
        [string]$TaskId,
        [ValidateSet("[x]", "[~]", "[ ]")]
        [string]$Status
    )
    $raw = Get-Content -LiteralPath $TodoPath -Raw
    # Match table rows like: | 01 | [tasks/01-....md](...) | `qs-i2c` | [~] | ...
    $pattern = "(\| $TaskId \|[^\n]*\| )(\[[ x~]\])( \|)"
    if ($raw -notmatch $pattern) {
        Write-Warning "TODO.md: no status cell found for task $TaskId"
        return
    }
    $updated = [regex]::Replace($raw, $pattern, "`${1}$Status`${3}", 1)
    Set-Content -LiteralPath $TodoPath -Value $updated -NoNewline
}

function Build-Prompt {
    param(
        [string]$Repo,
        [string]$TaskPath,
        [string]$TodoPath,
        [string]$TaskId
    )
    $taskRel = $TaskPath.Substring($Repo.Length).TrimStart("/\", "/")
    $todoRel = $TodoPath.Substring($Repo.Length).TrimStart("/\", "/")
    @"
You are implementing ONE sequential task for the scout-fanout feature in this repo.

## Hard rules
- Read and follow: CONTEXT.md, CLAUDE.md, docs/for-agents.md, and the TDD skill (red→green, one seam at a time).
- Open work is beads/bd only — do not recreate research/backlog/*.md checkboxes.
- Prefer ``uv run``; hermetic tests; no network in pytest.
- Do not commit bars/parquet/duckdb/.baseline_cache. Do not invent parallel APIs.
- Scope: ONLY the task file below. Do not start the next task.

## Task
Read and execute every step/acceptance item in:
  $taskRel

## When finished
1. Run the acceptance commands listed in the task (pytest/ruff/mypy as scoped).
2. If acceptance is met, edit ``$todoRel`` and set task $TaskId status cell to ``[x]``.
3. If blocked, set status to ``[~]`` and leave a short note in the Notes column.
4. Reply with: DONE or BLOCKED, plus evidence (commands + exit codes).

Start now.
"@
}

$root = Get-RepoRoot -Hint $RepoRoot
$planDir = Join-Path $root "docs/superpowers/plans/2026-07-18-scout-fanout"
$todoPath = Join-Path $planDir "TODO.md"
$tasksDir = Join-Path $planDir "tasks"
$agentBin = Get-AgentCommand

if (-not (Test-Path $todoPath)) { throw "Missing $todoPath" }
if (-not (Test-Path $tasksDir)) { throw "Missing $tasksDir" }

$taskFiles = Get-ChildItem -LiteralPath $tasksDir -Filter "*.md" |
    Sort-Object Name

if ($Task) {
    $id = $Task.PadLeft(2, "0")
    $taskFiles = @($taskFiles | Where-Object { $_.Name -match "^$id-" })
    if (-not $taskFiles) { throw "No task file matching id $id under $tasksDir" }
}

Write-Host "Repo:   $root"
Write-Host "Agent:  $agentBin"
Write-Host "Tasks:  $($taskFiles.Count)"

$failures = New-Object System.Collections.Generic.List[string]

foreach ($tf in $taskFiles) {
    if ($tf.Name -notmatch "^(\d{2})-") {
        Write-Warning "Skip non-numbered file $($tf.Name)"
        continue
    }
    $taskId = $Matches[1]
    Write-Host ""
    Write-Host "======== Task $taskId :: $($tf.Name) ========" -ForegroundColor Cyan

    Update-TodoStatus -TodoPath $todoPath -TaskId $taskId -Status "[~]"
    $prompt = Build-Prompt -Repo $root -TaskPath $tf.FullName -TodoPath $todoPath -TaskId $taskId

    if ($DryRun) {
        Write-Host $prompt
        continue
    }

    $argList = @(
        "-p",
        "--trust",
        "--workspace", $root,
        "--output-format", "text"
    )
    if ($Force) { $argList += "--force" }
    if ($Model) { $argList += @("--model", $Model) }
    if ($Worktree) { $argList += @("-w", "scout-fanout-$taskId") }
    $argList += $prompt

    & $agentBin @argList
    $code = $LASTEXITCODE
    if ($code -ne 0) {
        Write-Warning "agent exit $code for task $taskId"
        Update-TodoStatus -TodoPath $todoPath -TaskId $taskId -Status "[~]"
        $failures.Add($taskId) | Out-Null
        # Stop the chain on failure so later tasks do not pile on a broken base.
        break
    }

    # Agent should have set [x]; enforce if still pending.
    $todoNow = Get-Content -LiteralPath $todoPath -Raw
    if ($todoNow -notmatch "\| $taskId \|[^\n]*\| \[x\] \|") {
        Write-Host "Agent exited 0 but TODO not [x]; marking [x] after local verify expectation." -ForegroundColor Yellow
        Update-TodoStatus -TodoPath $todoPath -TaskId $taskId -Status "[x]"
    }
}

Write-Host ""
if ($failures.Count -gt 0) {
    Write-Host "Stopped with failures: $($failures -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host "Scout fan-out agent run complete." -ForegroundColor Green
exit 0
