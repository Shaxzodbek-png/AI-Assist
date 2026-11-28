# Radiuz'ni to'liq ishga tushirish: tekshiruv + Telegram bot + userbot (ikki alohida oynada).
# Ishga tushirish: radiuz papkasida o'ng tugma -> "Run with PowerShell"
#   yoki terminalda:  powershell -ExecutionPolicy Bypass -File .\start_radiuz.ps1
# To'xtatish: ochilgan oynalarda Ctrl+C (yoki oynani yoping).

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { Write-Host "XATO: .venv topilmadi ($py)" -ForegroundColor Red; Read-Host "Enter"; exit 1 }

Write-Host "== Radiuz tekshiruvi ==" -ForegroundColor Cyan
& $py -c "import config as c; c.require_data_dir(); print('Ma`lumotlar:', c.DATA_DIR, '| userbot rejimi:', c.USERBOT_MODE)"
if ($LASTEXITCODE -ne 0) { Read-Host "Yuqoridagi xatoni tuzating, Enter"; exit 1 }
& $py -c "from core.llm import ping; ok, info = ping(); print('Ollama:', 'OK' if ok else 'ISHLAMAYAPTI', '-', info); raise SystemExit(0 if ok else 1)"
if ($LASTEXITCODE -ne 0) { Write-Host "Ollama'ni ishga tushiring (ollama serve), keyin qayta urining." -ForegroundColor Red; Read-Host "Enter"; exit 1 }
& $py -c "from search import searx; ok, info = searx.ping(); print('SearXNG:', info.splitlines()[0])"

$bot = Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object { $_.CommandLine -match "telegram_bot\.bot|userbot\.main" }
if ($bot) { Write-Host "DIQQAT: Radiuz allaqachon ishlayapti (PID: $($bot.ProcessId -join ', ')). Ikkinchi nusxa ochilmadi." -ForegroundColor Yellow; Read-Host "Enter"; exit 0 }

$dir = $PSScriptRoot
Start-Process powershell -ArgumentList "-NoExit", "-Command", "`$Host.UI.RawUI.WindowTitle='Radiuz BOT'; Set-Location '$dir'; & '$py' -m telegram_bot.bot"
Start-Sleep -Seconds 2
Start-Process powershell -ArgumentList "-NoExit", "-Command", "`$Host.UI.RawUI.WindowTitle='Radiuz USERBOT'; Set-Location '$dir'; & '$py' -m userbot.main"
Write-Host "`nIshga tushdi: 'Radiuz BOT' va 'Radiuz USERBOT' oynalari. Jurnal: D:\RadiuzData\logs" -ForegroundColor Green
