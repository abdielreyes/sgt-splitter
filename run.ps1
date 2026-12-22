Set-Location $PSScriptRoot
# Pick up FFmpeg even if this window was opened before it was installed.
$env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User') + ';' + $env:Path
Start-Job { Start-Sleep 5; Start-Process 'http://127.0.0.1:8000' } | Out-Null
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
