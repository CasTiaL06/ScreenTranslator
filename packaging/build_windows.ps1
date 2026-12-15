# Builds the Portable zip and the Setup exe, verifies both, writes SHA256SUMS.txt.  Windows 10/11 x64.
#   powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 [-RequireInstaller] [-TestInstaller] [-ExpectedTag v0.2.1]
# -RequireInstaller : fail (non-zero exit) when the Setup exe could not be produced. CI always uses it.
# -TestInstaller    : silently install the Setup exe into a temp folder, run --self-test from there, uninstall.
# v0.2.0 bug: the Inno Setup lookup used "$env:ProgramFiles(x86)\...", which PowerShell parses as $env:ProgramFiles
# followed by the literal text "(x86)". The path never existed, the Setup step was silently skipped with a warning
# and the build still reported success. The braced form ${env:ProgramFiles(x86)} below is the fix.
param([switch]$RequireInstaller, [switch]$TestInstaller, [string]$ExpectedTag = "")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Version = (Select-String -Path "version.py" -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value
Write-Host "== Screen Translator $Version =="
if ($ExpectedTag -ne "" -and $ExpectedTag -ne "v$Version") { throw "Tag '$ExpectedTag' does not match version.py ($Version)" }

if (-not (Test-Path ".venv")) { py -3.12 -m venv .venv }
$Py = Join-Path $Root ".venv\Scripts\python.exe"
& $Py -m pip install --upgrade pip
& $Py -m pip install -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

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
if (@(Get-ChildItem -Recurse -Filter *.onnx $App).Count -lt 2) { throw "OCR models are missing from the build" }

function Invoke-SelfTest([string]$Exe) {
    $env:SCREEN_TRANSLATOR_HOME = Join-Path $env:TEMP ("st-selftest-" + [guid]::NewGuid().ToString("N"))
    $p = Start-Process -FilePath $Exe -ArgumentList "--self-test" -PassThru -Wait
    $report = Join-Path $env:SCREEN_TRANSLATOR_HOME "selftest.txt"
    if (Test-Path $report) { Get-Content $report }
    Remove-Item Env:\SCREEN_TRANSLATOR_HOME
    if ($p.ExitCode -ne 0) { throw "self-test failed for $Exe" }
}
Write-Host "== self-test of the packaged exe =="
Invoke-SelfTest "$App\ScreenTranslator.exe"

Write-Host "== portable zip =="
$Stage = "dist\portable\ScreenTranslator"
New-Item -ItemType Directory -Force $Stage | Out-Null
Copy-Item -Recurse -Force "$App\*" $Stage
New-Item -ItemType File -Force "$Stage\portable.flag" | Out-Null          # settings go to .\data next to the exe
Set-Content "$Stage\README-portable.txt" "Run ScreenTranslator.exe. Settings are stored in the 'data' folder next to it. The API key is kept in Windows Credential Manager of the current user."
$Zip = "dist\ScreenTranslator-v$Version-win-x64-Portable.zip"
Compress-Archive -Path "dist\portable\ScreenTranslator" -DestinationPath $Zip -Force
if (-not (Test-Path $Zip) -or (Get-Item $Zip).Length -lt 1MB) { throw "Portable zip was not created correctly" }

Write-Host "== installer =="
$Setup = "dist\ScreenTranslator-v$Version-win-x64-Setup.exe"
$candidates = @(
    (Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6\ISCC.exe"),
    (Join-Path $env:ProgramFiles "Inno Setup 6\ISCC.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe")
)
$cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
if ($cmd) { $candidates += $cmd.Source }
$Iscc = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if ($Iscc) {
    Write-Host "Using $Iscc"
    & $Iscc "/DAppVersion=$Version" packaging\installer.iss
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed" }
} elseif ($RequireInstaller) {
    throw "Inno Setup (ISCC.exe) not found; searched: $($candidates -join '; ')"
} else {
    Write-Warning "Inno Setup 6 not found: the Setup exe was NOT built (portable zip only)."
}
if ($RequireInstaller -and -not (Test-Path $Setup)) { throw "Setup exe was not produced: $Setup" }

if ($TestInstaller -and (Test-Path $Setup)) {
    Write-Host "== silent install / self-test / uninstall =="
    $Dir = Join-Path $env:TEMP ("st-install-" + [guid]::NewGuid().ToString("N"))
    $i = Start-Process -FilePath $Setup -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=`"$Dir`"" -PassThru -Wait
    if ($i.ExitCode -ne 0) { throw "silent install failed ($($i.ExitCode))" }
    if (-not (Test-Path "$Dir\ScreenTranslator.exe")) { throw "installed exe missing in $Dir" }
    Invoke-SelfTest "$Dir\ScreenTranslator.exe"
    $u = Start-Process -FilePath "$Dir\unins000.exe" -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART" -PassThru -Wait
    if ($u.ExitCode -ne 0) { throw "silent uninstall failed ($($u.ExitCode))" }
}

$assets = @($Zip)
if (Test-Path $Setup) { $assets += $Setup }
$assets | ForEach-Object { "$((Get-FileHash $_ -Algorithm SHA256).Hash.ToLower())  $(Split-Path $_ -Leaf)" } | Set-Content dist\SHA256SUMS.txt -Encoding ascii
Get-Content dist\SHA256SUMS.txt
Write-Host "== done: $($assets.Count) package(s) =="
