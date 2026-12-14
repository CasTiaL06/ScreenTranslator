# Builds the Portable zip and (if Inno Setup is installed) the Setup exe.  Run on Windows 10/11 x64:
#   powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Version = (Select-String -Path "version.py" -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value
Write-Host "== Screen Translator $Version =="

if (-not (Test-Path ".venv")) { py -3.12 -m venv .venv }
$Py = Join-Path $Root ".venv\Scripts\python.exe"
& $Py -m pip install --upgrade pip
& $Py -m pip install -r requirements-dev.txt

Write-Host "== tests =="
& $Py -m unittest discover -s tests -t .
if ($LASTEXITCODE -ne 0) { throw "unit tests failed" }
& $Py tools\check_names.py
if ($LASTEXITCODE -ne 0) { throw "static name check failed" }
if (-not (Test-Path "assets\app.ico")) { & $Py tools\make_icon.py }

Write-Host "== PyInstaller =="
Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue
& $Py -m PyInstaller packaging\ScreenTranslator.spec --noconfirm --clean
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$App = "dist\ScreenTranslator"
if (-not (Test-Path "$App\ScreenTranslator.exe")) { throw "ScreenTranslator.exe was not produced" }
$models = Get-ChildItem -Recurse -Filter *.onnx $App
if ($models.Count -lt 2) { throw "OCR models are missing from the build" }

Write-Host "== self-test of the packaged exe =="
$env:SCREEN_TRANSLATOR_HOME = Join-Path $env:TEMP "st-selftest"
Remove-Item -Recurse -Force $env:SCREEN_TRANSLATOR_HOME -ErrorAction SilentlyContinue
$p = Start-Process -FilePath "$App\ScreenTranslator.exe" -ArgumentList "--self-test" -PassThru -Wait
Get-Content (Join-Path $env:SCREEN_TRANSLATOR_HOME "selftest.txt")
Remove-Item Env:\SCREEN_TRANSLATOR_HOME
if ($p.ExitCode -ne 0) { throw "self-test failed" }

Write-Host "== portable zip =="
$Stage = "dist\portable\ScreenTranslator"
New-Item -ItemType Directory -Force $Stage | Out-Null
Copy-Item -Recurse -Force "$App\*" $Stage
New-Item -ItemType File -Force "$Stage\portable.flag" | Out-Null          # settings go to .\data next to the exe
Set-Content "$Stage\README-portable.txt" "Run ScreenTranslator.exe. Settings are stored in the 'data' folder next to it. The API key is kept in Windows Credential Manager of the current user."
$Zip = "dist\ScreenTranslator-Portable-v$Version-win-x64.zip"
Compress-Archive -Path "dist\portable\ScreenTranslator" -DestinationPath $Zip -Force

Write-Host "== installer =="
$Iscc = @("$env:ProgramFiles(x86)\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($Iscc) { & $Iscc "/DAppVersion=$Version" packaging\installer.iss } else { Write-Warning "Inno Setup 6 not found: Setup exe skipped (portable zip is ready)." }

Get-ChildItem dist\*.zip, dist\*.exe | ForEach-Object { "$((Get-FileHash $_.FullName -Algorithm SHA256).Hash)  $($_.Name)" } | Set-Content dist\SHA256SUMS.txt
Get-Content dist\SHA256SUMS.txt
