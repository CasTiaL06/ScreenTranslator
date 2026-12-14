# Windows-only measurements for FAZ_01_REPORT.md. Run against the built exe:
#   powershell -File tools\measure_windows.ps1 -Exe dist\ScreenTranslator\ScreenTranslator.exe
param([string]$Exe = "dist\ScreenTranslator\ScreenTranslator.exe", [int]$IdleSeconds = 60)
$env:SCREEN_TRANSLATOR_HOME = Join-Path $env:TEMP "st-measure"
Remove-Item -Recurse -Force $env:SCREEN_TRANSLATOR_HOME -ErrorAction SilentlyContinue
$sw = [Diagnostics.Stopwatch]::StartNew()
$p = Start-Process $Exe -ArgumentList "--minimized" -PassThru
while (-not $p.HasExited -and $p.MainWindowHandle -eq 0 -and $sw.Elapsed.TotalSeconds -lt 30) { Start-Sleep -Milliseconds 100; $p.Refresh(); if ($sw.Elapsed.TotalSeconds -gt 3) { break } }
Start-Sleep -Seconds 3; $p.Refresh()
"Idle working set (MB) 3s after launch : {0:N0}" -f ($p.WorkingSet64 / 1MB)
$cpu0 = $p.TotalProcessorTime; Start-Sleep -Seconds $IdleSeconds; $p.Refresh()
"Idle CPU over $IdleSeconds s (%)           : {0:N2}" -f (100 * ($p.TotalProcessorTime - $cpu0).TotalSeconds / $IdleSeconds / [Environment]::ProcessorCount)
"Idle working set (MB) after $IdleSeconds s    : {0:N0}" -f ($p.WorkingSet64 / 1MB)
"See <data>\logs\screen_translator.log for the 'ready in N ms' startup line."
$p.CloseMainWindow() | Out-Null; Start-Sleep -Seconds 1
if (-not $p.HasExited) { Stop-Process $p -Force }
Start-Sleep -Seconds 2
"Leftover ScreenTranslator processes after exit: {0}" -f (@(Get-Process ScreenTranslator -ErrorAction SilentlyContinue).Count)
Remove-Item Env:\SCREEN_TRANSLATOR_HOME
