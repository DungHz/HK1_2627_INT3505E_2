#!/usr/bin/env pwsh
# Kịch bản curl chứng minh 4 lớp bảo vệ hoạt động trên Social Network API (BTVN Bài 2)
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = "d:\INT3505E_2\api_session_10\.venv\Scripts\python.exe"
$Port = 5062
$Base = "http://127.0.0.1:$Port"

$env:JWT_SECRET = "session6-curl-access-secret-32bytes!!"
$env:REFRESH_SECRET = "session6-curl-refresh-secret-32bytes!!"
$env:DATABASE_URL = "sqlite:///$Root/instance/curl_session6.db"
$env:RATELIMIT_STORAGE_URI = "memory://"
$env:FORCE_HTTPS = "true"
$env:TRUST_PROXY = "true"
$env:PORT = "$Port"

if (Test-Path "$Root\instance\curl_session6.db") { Remove-Item "$Root\instance\curl_session6.db" -Force }

$proc = Start-Process -FilePath $Python -ArgumentList "$Root\app.py" -PassThru -WindowStyle Hidden
try {
    Start-Sleep -Seconds 2

    Write-Output "=== LOP 2 (Talisman): HTTP tu dong redirect 302 sang HTTPS + Security Headers ==="
    curl.exe -sS -i "$Base/posts/post-public-1"

    Write-Output "`n=== LOP 2 (Talisman): HTTPS tra HSTS, CSP, nosniff, X-Frame-Options, Cache-Control ==="
    curl.exe -sS -i "$Base/posts/post-public-1" -H "X-Forwarded-Proto: https"

    Write-Output "`n=== LOP 1 & 4 (Auth): POST /auth/login lay JWT cho Alice va Bob ==="
    $aliceJson = ('{"username":"alice","password":"AliceStrong!2026"}' | curl.exe -sS -X POST "$Base/auth/login" -H "X-Forwarded-Proto: https" -H "Content-Type: application/json" --data-binary "@-")
    $bobJson = ('{"username":"bob","password":"BobStrong!2026"}' | curl.exe -sS -X POST "$Base/auth/login" -H "X-Forwarded-Proto: https" -H "Content-Type: application/json" --data-binary "@-")
    $aliceToken = ($aliceJson | ConvertFrom-Json).access_token
    $bobToken = ($bobJson | ConvertFrom-Json).access_token
    Write-Output "Alice login OK (access_token length = $($aliceToken.Length))"
    Write-Output "Bob login OK (access_token length = $($bobToken.Length))"

    Write-Output "`n=== LOP 4 (JWT Negative): POST /posts khong co token -> 401 ==="
    '{"content":"unauthenticated"}' | curl.exe -sS -i -X POST "$Base/posts" `
        -H "X-Forwarded-Proto: https" -H "Content-Type: application/json" --data-binary "@-"

    Write-Output "`n=== LOP 4 (Input Validation / Mass Assignment): chèn author_id -> 422 ==="
    '{"content":"hello","author_id":"user-bob"}' | curl.exe -sS -i -X POST "$Base/posts" `
        -H "X-Forwarded-Proto: https" -H "Authorization: Bearer $aliceToken" `
        -H "Content-Type: application/json" --data-binary "@-"

    Write-Output "`n=== LOP 4 (CRUD + BOLA): Alice tao post private -> 201 ==="
    $createdResp = ('{"content":"Bi mat cua Alice","visibility":"private"}' | curl.exe -sS -X POST "$Base/posts" `
        -H "X-Forwarded-Proto: https" -H "Authorization: Bearer $aliceToken" `
        -H "Content-Type: application/json" --data-binary "@-")
    Write-Output $createdResp
    $postId = ($createdResp | ConvertFrom-Json).id

    Write-Output "`n=== LOP 4 (BOLA): Bob co gang PATCH post cua Alice -> 403 Forbidden ==="
    '{"content":"hacked by bob"}' | curl.exe -sS -i -X PATCH "$Base/posts/$postId" `
        -H "X-Forwarded-Proto: https" -H "Authorization: Bearer $bobToken" `
        -H "Content-Type: application/json" --data-binary "@-"

    Write-Output "`n=== LOP 3 (Flask-Limiter): Gui lien tiep POST /posts vuot 10/minute -> 429 ==="
    for ($i = 1; $i -le 9; $i++) {
        $code = ("{`"content`":`"post-$i`",`"visibility`":`"public`"}" | curl.exe -sS -o NUL -w "%{http_code}" -X POST "$Base/posts" `
            -H "X-Forwarded-Proto: https" -H "Authorization: Bearer $aliceToken" `
            -H "Content-Type: application/json" --data-binary "@-")
        Write-Output "Alice POST /posts burst #$i -> HTTP $code"
    }
    '{"content":"overflow"}' | curl.exe -sS -i -X POST "$Base/posts" `
        -H "X-Forwarded-Proto: https" -H "Authorization: Bearer $aliceToken" `
        -H "Content-Type: application/json" --data-binary "@-"

    Write-Output "`n=== LOP 3 (Flask-Limiter Login IP): Brute-force /auth/login qua 5/minute -> 429 ==="
    for ($i = 1; $i -le 4; $i++) {
        $code = ('{"username":"alice","password":"wrong"}' | curl.exe -sS -o NUL -w "%{http_code}" -X POST "$Base/auth/login" `
            -H "X-Forwarded-Proto: https" -H "Content-Type: application/json" --data-binary "@-")
        Write-Output "Login attempt #$($i+2) -> HTTP $code"
    }
    '{"username":"alice","password":"wrong"}' | curl.exe -sS -i -X POST "$Base/auth/login" `
        -H "X-Forwarded-Proto: https" -H "Content-Type: application/json" --data-binary "@-"
}
finally {
    if ($proc -and !$proc.HasExited) { Stop-Process -Id $proc.Id -Force }
    if (Test-Path "$Root\instance\curl_session6.db") { Remove-Item "$Root\instance\curl_session6.db" -Force }
}
