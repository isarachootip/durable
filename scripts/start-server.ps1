# เริ่ม Temporal dev server (ข้อมูลเก็บถาวรใน data\temporal.db, UI ที่ http://localhost:8233)
Set-Location (Split-Path $PSScriptRoot -Parent)
New-Item -ItemType Directory -Force data | Out-Null
.\tools\temporal.exe server start-dev --db-filename data\temporal.db --ui-port 8233
