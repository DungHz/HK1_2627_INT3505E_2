#!/usr/bin/env pwsh
# Xuất PNG dashboard Grafana 4 panel RED qua grafana-image-renderer
param(
    [string]$GrafanaUrl = "http://127.0.0.1:3000",
    [string]$OutFile = "dashboard_red.png"
)
$ErrorActionPreference = "Stop"

$renderUrl = "$GrafanaUrl/render/d/btvn3-red-4panels/flask-api-red-monitoring-dashboard-4-panels?orgId=1&from=now-15m&to=now&width=1600&height=950&kiosk"
Write-Output "[export] Rendering Grafana dashboard PNG from $renderUrl ..."
curl.exe -fsS -u "admin:admin" "$renderUrl" -o "$OutFile"
Write-Output "[export] Saved PNG dashboard to: $(Resolve-Path $OutFile)"
