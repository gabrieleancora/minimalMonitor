$ErrorActionPreference = 'Stop'
$evidence = Join-Path (Get-Location) ('validation/wp06/evidence/windows-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $evidence -ErrorAction Stop | Out-Null
function Check([string]$name, [string]$program, [string[]]$arguments) {
    & $program @arguments *> (Join-Path $evidence ($name + '.log'))
    $status = $LASTEXITCODE
    "$name`t$status" | Add-Content (Join-Path $evidence 'exits.tsv')
    if ($status -ne 0) { throw "$name failed; inspect $evidence" }
    Write-Output "$name passed"
}
Check 'fmt' 'cargo' @('fmt','--all','--','--check')
Check 'clippy' 'cargo' @('clippy','--locked','--all-targets','--','-D','warnings')
Check 'test' 'cargo' @('test','--locked')
Check 'build' 'cargo' @('build','--locked')
Check 'recovery' 'python' @('validation/wp06/recovery.py','target/debug/minimalmonitor.exe')
Check 'interrupted-restore' 'python' @('validation/wp06/interrupted-restore.py','target/debug/minimalmonitor.exe')
Check 'preflight' 'python' @('validation/wp06/test-preflight.py')
