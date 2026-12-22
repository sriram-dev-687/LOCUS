$ErrorActionPreference = "Stop"
$previous = $env:LLM_PROVIDER
Push-Location $PSScriptRoot
try {
    $env:LLM_PROVIDER = "ollama"
    docker compose up --build -d
    if ($LASTEXITCODE) { throw "Compose startup failed" }
    docker compose run --rm agent selftest
    if ($LASTEXITCODE) { throw "Selftest failed" }
    docker compose run --rm agent run --incident /data/incidents/shipment-delay
    if ($LASTEXITCODE) { throw "Investigation failed" }
    docker compose run --rm agent replay --trace /app/out/shipment-delay/trace.json
    if ($LASTEXITCODE) { throw "Replay failed" }
    Write-Output "Review http://127.0.0.1:8080/reports/shipment-delay"
} finally {
    $env:LLM_PROVIDER = $previous
    Pop-Location
}
