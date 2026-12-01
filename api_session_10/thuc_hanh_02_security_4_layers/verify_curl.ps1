#!/usr/bin/env pwsh
# Kiểm thử thực tế 4 lớp bảo vệ bằng curl.exe cho Thực hành 5.4
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = "d:\INT3505E_2\api_session_10\.venv\Scripts\python.exe"
$Port = 5054
$Base = "http://127.0.0.1:$Port"

$env:JWT_SECRET = "demo-secret-key-for-session10-32bytes!!"
$env:DATABASE_URL = "sqlite:///$Root/instance/curl_demo.db"
$env:RATELIMIT_STORAGE_URI = "memory://"
$env:FORCE_HTTPS = "true"
$env:TRUST_PROXY = "true"
$env:PORT = "$Port"

if (Test-Path "$Root\instance\curl_demo.db") { Remove-Item "$Root\instance\curl_demo.db" -Force }

$proc = Start-Process -FilePath $Python -ArgumentList "$Root\app_secure.py" -PassThru -WindowStyle Hidden
try {
    Start-Sleep -Seconds 2

    $validJwt = (& $Python "$Root\gen_token.py" --sub "student-01").Trim()
    $expiredJwt = (& $Python "$Root\gen_token.py" --sub "student-01" --expired).Trim()
    $badJwt = (& $Python "$Root\gen_token.py" --sub "student-01" --wrong-secret).Trim()

    Write-Output "=== [1] HTTP -> HTTPS redirect (Flask-Talisman force_https=True) ==="
    curl.exe -sS -i "$Base/healthz"

    Write-Output "`n=== [2] 401 - Thieu token ==="
    '{"name":"book"}' | curl.exe -sS -i -X POST "$Base/items" `
        -H "X-Forwarded-Proto: https" `
        -H "Content-Type: application/json" `
        --data-binary "@-"

    Write-Output "`n=== [3] 401 - Token sai chu ky ==="
    '{"name":"book"}' | curl.exe -sS -i -X POST "$Base/items" `
        -H "X-Forwarded-Proto: https" `
        -H "Authorization: Bearer $badJwt" `
        -H "Content-Type: application/json" `
        --data-binary "@-"

    Write-Output "`n=== [4] 401 - Token het han ==="
    '{"name":"book"}' | curl.exe -sS -i -X POST "$Base/items" `
        -H "X-Forwarded-Proto: https" `
        -H "Authorization: Bearer $expiredJwt" `
        -H "Content-Type: application/json" `
        --data-binary "@-"

    Write-Output "`n=== [5] 400 - Input validation (name rong) ==="
    '{"name":""}' | curl.exe -sS -i -X POST "$Base/items" `
        -H "X-Forwarded-Proto: https" `
        -H "Authorization: Bearer $validJwt" `
        -H "Content-Type: application/json" `
        --data-binary "@-"

    Write-Output "`n=== [6] 201 - Token hop le + JSON hop le + Security Headers + RateLimit Headers ==="
    '{"name":"book"}' | curl.exe -sS -i -X POST "$Base/items" `
        -H "X-Forwarded-Proto: https" `
        -H "Authorization: Bearer $validJwt" `
        -H "Content-Type: application/json" `
        --data-binary "@-"

    Write-Output "`n=== [7] Parameterized SQL chong SQL Injection (?name=' OR 1=1 --) ==="
    curl.exe -sS -i -G "$Base/items/by-name" `
        --data-urlencode "name=' OR 1=1 --" `
        -H "X-Forwarded-Proto: https" `
        -H "Authorization: Bearer $validJwt"

    Write-Output "`n=== [8] 429 - Vuot rate-limit 10/minute voi cung JWT user ==="
    for ($i = 1; $i -le 9; $i++) {
        $payload = "{`"name`":`"item-$i`"}"
        $code = $payload | curl.exe -sS -o NUL -w "%{http_code}" -X POST "$Base/items" `
            -H "X-Forwarded-Proto: https" `
            -H "Authorization: Bearer $validJwt" `
            -H "Content-Type: application/json" `
            --data-binary "@-"
        Write-Output "POST /items #$($i+2): HTTP $code"
    }
    Write-Output "--- Chi tiet response 429 ---"
    '{"name":"overflow"}' | curl.exe -sS -i -X POST "$Base/items" `
        -H "X-Forwarded-Proto: https" `
        -H "Authorization: Bearer $validJwt" `
        -H "Content-Type: application/json" `
        --data-binary "@-"
}
finally {
    if ($proc -and !$proc.HasExited) {
        Stop-Process -Id $proc.Id -Force
    }
    if (Test-Path "$Root\instance\curl_demo.db") { Remove-Item "$Root\instance\curl_demo.db" -Force }
}
