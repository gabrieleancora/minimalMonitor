$ErrorActionPreference = 'Stop'
# Reuse the established assertions, with a fresh output directory. Preserve WP-05 evidence.
$evidenceRoot = if ($env:MM_WP07_BROWSER_EVIDENCE) { $env:MM_WP07_BROWSER_EVIDENCE.Replace('\','/') } else { 'validation/wp07/evidence' }
$destination = Join-Path (Get-Location) $evidenceRoot
New-Item -ItemType Directory -Force $destination | Out-Null
foreach ($item in @(@('browser-review.mjs','browser'), @('refresh-regressions.mjs','corrections'))) {
    $source = Join-Path (Get-Location) ('validation/wp05/' + $item[0])
    $runner = Join-Path $destination $item[0]
    $content = [System.IO.File]::ReadAllText($source).Replace(('validation/wp05/evidence/' + $item[1]), ($evidenceRoot + '/' + $item[1]))
    [System.IO.File]::WriteAllText($runner, $content)
    Get-FileHash -Algorithm SHA256 $source | Format-List | Out-File (Join-Path $destination 'browser-inputs.txt') -Append
    & node $runner *> (Join-Path $destination ($item[1] + '.log'))
    if ($LASTEXITCODE -ne 0) { throw ('Browser check failed: ' + $item[0]) }
    Write-Output ($item[0] + ' PASS')
}
