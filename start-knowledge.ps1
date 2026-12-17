$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (!(Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Install Docker Desktop and enable Linux containers.'
}
docker desktop start
if ($LASTEXITCODE) { throw 'Docker Desktop is not ready.' }
docker compose -f compose.knowledge.yaml up -d --wait --wait-timeout 120
if ($LASTEXITCODE) { throw 'Milvus startup failed. Check docker compose -f compose.knowledge.yaml logs.' }
& .\start-monitoring.ps1
$status = Invoke-RestMethod -Uri 'http://127.0.0.1:5173/api/v1/knowledge/health' -TimeoutSec 8
if (!$status.milvus) { throw 'Milvus REST unavailable.' }
Write-Output 'GEO Knowledge ready: http://127.0.0.1:5173/knowledge'
