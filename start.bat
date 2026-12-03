@echo off
cd /d "%~dp0"
echo Cleaning up any previous ManualForge Studio server on port 8787...
powershell -NoProfile -Command "$pids = @(Get-NetTCPConnection -LocalPort 8787 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess); $parents = @(Get-CimInstance Win32_Process -Filter \"name='python.exe'\" | Where-Object { $_.CommandLine -match 'app\.main:app.*8787' } | Select-Object -ExpandProperty ProcessId); $children = @(Get-CimInstance Win32_Process -Filter \"name='python.exe'\" | Where-Object { $_.ParentProcessId -in $parents } | Select-Object -ExpandProperty ProcessId); ($pids + $parents + $children | Sort-Object -Unique) | Where-Object { $_ -gt 0 } | ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }"
echo Starting ManualForge Studio on http://127.0.0.1:8787 ...
start "" http://127.0.0.1:8787
python -m uvicorn app.main:app --host 127.0.0.1 --port 8787
pause
