$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { throw 'See docs/monitoring/run.md for installation.' }

function Start-GeoProcess($File, $Arguments, $Folder, $Label) {
    $log = Join-Path $PSScriptRoot "$Label-start.log"
    Start-Process -WindowStyle Hidden -FilePath $File -ArgumentList $Arguments -WorkingDirectory $Folder -RedirectStandardError $log
}
function Wait-GeoUrl($Url) {
    foreach ($attempt in 1..24) {
        try { return Invoke-RestMethod -Uri $Url -TimeoutSec 3 }
        catch { Start-Sleep -Seconds 1 }
    }
    throw "Could not start $Url. Check MySQL, backend/.env and *-start.log"
}
if (!(Get-NetTCPConnection -State Listen -LocalPort 8000 -ErrorAction SilentlyContinue)) {
    Start-GeoProcess $python '-m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir backend' $PSScriptRoot 'api'
}
$api='http://127.0.0.1:8000/api/v1/monitoring/capabilities'
$cap = Wait-GeoUrl $api
if (!$cap.models) { throw 'Check port 8000.' }
if (!$cap.worker) {
    Start-GeoProcess $python '-m backend.app.monitoring.worker' $PSScriptRoot 'monitor'
    foreach ($attempt in 1..20) {
        Start-Sleep -Seconds 1
        $cap = Wait-GeoUrl $api
        if ($cap.worker) { break }
    }
    if (!$cap.worker) { throw 'Worker offline. Check monitor-start.log.' }
}
if (!(Get-NetTCPConnection -State Listen -LocalPort 5173 -ErrorAction SilentlyContinue)) {
    Start-GeoProcess (Get-Command node.exe).Source 'node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173 --strictPort' (Join-Path $PSScriptRoot 'frontend') 'vite'
}
$status = Wait-GeoUrl 'http://127.0.0.1:5173/api/v1/monitoring/capabilities'
if (!$status.worker) { throw 'Verify the proxy on port 5173.' }
Write-Output 'GEO Scope ready: http://127.0.0.1:5173/monitoring'

