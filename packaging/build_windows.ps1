# Builds the Portable zip and the Setup exe, verifies both, writes SHA256SUMS.txt.  Windows 10/11 x64.
#   powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 [-RequireInstaller] [-TestInstaller] [-Version 0.2.2]
# -RequireInstaller : fail (non-zero exit) when the Setup exe could not be produced. CI always uses it.
# -TestInstaller    : silently install the Setup exe into a temp folder, run --self-test from there, uninstall.
# -Version          : release version for the app, the installer and the file names (CI passes the Git tag, e.g. v0.2.2).
#                     It is NOT compared with version.py; it is stamped into the working copy of version.py after the tests.
#                     Without it the version in version.py is used.
# v0.2.0 bug: the Inno Setup lookup used "$env:ProgramFiles(x86)\...", which PowerShell parses as $env:ProgramFiles
# followed by the literal text "(x86)". The path never existed, the Setup step was silently skipped with a warning
# and the build still reported success. The braced form ${env:ProgramFiles(x86)} below is the fix.
param([switch]$RequireInstaller, [switch]$TestInstaller, [string]$Version = "")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$SourceVersion = (Select-String -Path "version.py" -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value


# ---- bounded process helpers -------------------------------------------------------------------------------
# v0.2.1 CI hung for 5 h in the uninstall step because every stage used `Start-Process -Wait` (no time limit).
# Each stage below has its own timeout, kills the whole process tree on timeout and prints the Inno log.
$StageTimeoutSec = @{ install = 120; selftest = 120; uninstall = 120; uninstall_cleanup = 60 }

function Show-Log([string]$LogFile) {
    if ($LogFile -and (Test-Path $LogFile)) {
        Write-Host "---- last lines of $LogFile ----"
        Get-Content $LogFile -Tail 60 | ForEach-Object { Write-Host $_ }
        Write-Host "---- end of log ----"
    }
}

function Stop-Tree([int]$ProcId) {
    # taskkill writes to stderr when the process is already gone; with $ErrorActionPreference = "Stop" that would
    # raise inside the timeout handler and hide the real error, so it is handled locally.
    try { $ErrorActionPreference = "Continue"; & taskkill.exe /PID $ProcId /T /F *> $null }
    catch { Write-Host "taskkill: $($_.Exception.Message)" }
}

function Invoke-Stage([string]$Name, [string]$File, [string[]]$Arguments, [int]$TimeoutSec, [string]$LogFile = "") {
    Write-Host "[$Name] start (timeout ${TimeoutSec}s): $File $($Arguments -join ' ')"
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $p = Start-Process -FilePath $File -ArgumentList $Arguments -PassThru
    $null = $p.Handle                                   # keep the handle so ExitCode is readable after WaitForExit
    if (-not $p.WaitForExit($TimeoutSec * 1000)) {
        Write-Host "::error title=Stage '$Name' timed out::no exit after ${TimeoutSec}s - killing the process tree"
        Get-Process | Where-Object { $_.Id -eq $p.Id -or $_.ProcessName -like "unins*" -or $_.ProcessName -like "ScreenTranslator*" } |
            ForEach-Object { Write-Host "  still running: $($_.ProcessName) (pid $($_.Id))" }
        Stop-Tree $p.Id
        Show-Log $LogFile
        throw "[$Name] timed out after ${TimeoutSec}s"
    }
    Write-Host "[$Name] exited with code $($p.ExitCode) after $([int]$sw.Elapsed.TotalSeconds)s"
    if ($p.ExitCode -ne 0) { Show-Log $LogFile }
    return $p.ExitCode
}

function Invoke-SelfTest([string]$Exe, [string]$Stage = "selftest", [string]$ExpectVersion = "") {
    $env:SCREEN_TRANSLATOR_HOME = Join-Path $env:TEMP ("st-selftest-" + [guid]::NewGuid().ToString("N"))
    try { $code = Invoke-Stage $Stage $Exe @("--self-test") $StageTimeoutSec.selftest }
    finally {
        $report = Join-Path $env:SCREEN_TRANSLATOR_HOME "selftest.txt"
        $reportText = ""
        if (Test-Path $report) { $reportText = Get-Content $report -Raw; Write-Host $reportText }
        Remove-Item Env:\SCREEN_TRANSLATOR_HOME -ErrorAction SilentlyContinue
    }
    if ($code -ne 0) { throw "[$Stage] self-test failed (exit code $code) for $Exe" }
    if ($ExpectVersion -ne "" -and $reportText -notmatch [regex]::Escape("Screen Translator $ExpectVersion self-test")) {
        throw "[$Stage] the executable does not report version $ExpectVersion (see self-test output above)"
    }
}

if (-not (Test-Path ".venv")) { py -3.12 -m venv .venv }
$Py = Join-Path $Root ".venv\Scripts\python.exe"
if ($Version -eq "") { $Version = $SourceVersion }
$Version = (& $Py tools\stamp_version.py --normalize $Version | Out-String).Trim()     # strips a leading v, validates file-name safety
if ($LASTEXITCODE -ne 0 -or $Version -eq "") { throw "Invalid release version" }
Write-Host "== Screen Translator $Version (version.py in the repository: $SourceVersion) =="
& $Py -m pip install --upgrade pip
& $Py -m pip install -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

Write-Host "== tests =="
& $Py -m unittest discover -s tests -t .
if ($LASTEXITCODE -ne 0) { throw "unit tests failed" }
& $Py tools\check_names.py
if ($LASTEXITCODE -ne 0) { throw "static name check failed" }
if (-not (Test-Path "assets\app.ico")) { & $Py tools\make_icon.py }

if ($Version -ne $SourceVersion) {
    Write-Host "== stamping release version $Version into version.py (working copy only) =="
    & $Py tools\stamp_version.py $Version
    if ($LASTEXITCODE -ne 0) { throw "Could not stamp version $Version" }
}
$stamped = (& $Py tools\stamp_version.py --show | Out-String).Trim()
if ($stamped -ne $Version) { throw "version.py says '$stamped' but the build version is '$Version'" }

Write-Host "== PyInstaller =="
Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue
& $Py -m PyInstaller packaging\ScreenTranslator.spec --noconfirm --clean
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
$App = "dist\ScreenTranslator"
if (-not (Test-Path "$App\ScreenTranslator.exe")) { throw "ScreenTranslator.exe was not produced" }
if (@(Get-ChildItem -Recurse -Filter *.onnx $App).Count -lt 2) { throw "OCR models are missing from the build" }

Write-Host "== self-test of the packaged exe =="
Invoke-SelfTest "$App\ScreenTranslator.exe" "selftest" $Version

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
    $id = [guid]::NewGuid().ToString("N")
    $Dir = Join-Path $env:TEMP "st-install-$id"
    $InLog = Join-Path $env:TEMP "st-install-$id.log"
    $UnLog = Join-Path $env:TEMP "st-uninstall-$id.log"

    $code = Invoke-Stage "install" $Setup @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=`"$Dir`"", "/LOG=`"$InLog`"") $StageTimeoutSec.install $InLog
    if ($code -ne 0) { throw "[install] silent install failed (exit code $code)" }
    if (-not (Test-Path "$Dir\ScreenTranslator.exe")) { Show-Log $InLog; throw "[install] ScreenTranslator.exe missing in $Dir" }

    Invoke-SelfTest "$Dir\ScreenTranslator.exe" "selftest-installed" $Version

    # The uninstaller must not wait for input: /VERYSILENT + /SUPPRESSMSGBOXES, and installer.iss skips the
    # "remove settings?" question (and keeps settings + API key) whenever the uninstall is silent.
    $code = Invoke-Stage "uninstall" "$Dir\unins000.exe" @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=`"$UnLog`"") $StageTimeoutSec.uninstall $UnLog
    if ($code -ne 0) { throw "[uninstall] silent uninstall failed (exit code $code)" }
    # Inno finishes the removal in a temporary copy of the uninstaller after the first process has exited.
    $deadline = (Get-Date).AddSeconds($StageTimeoutSec.uninstall_cleanup)
    while ((Test-Path "$Dir\ScreenTranslator.exe") -and ((Get-Date) -lt $deadline)) { Start-Sleep -Milliseconds 500 }
    if (Test-Path "$Dir\ScreenTranslator.exe") {
        Write-Host "::error title=Uninstall did not finish::files are still present after $($StageTimeoutSec.uninstall_cleanup)s"
        Get-Process | Where-Object { $_.ProcessName -like "unins*" -or $_.ProcessName -like "_unin*" } |
            ForEach-Object { Write-Host "  still running: $($_.ProcessName) (pid $($_.Id))"; Stop-Tree $_.Id }
        Show-Log $UnLog
        throw "[uninstall] the uninstaller did not remove the application within $($StageTimeoutSec.uninstall_cleanup)s"
    }
    Write-Host "[uninstall] application files removed"
}

$assets = @($Zip)
if (Test-Path $Setup) { $assets += $Setup }
$assets | ForEach-Object { "$((Get-FileHash $_ -Algorithm SHA256).Hash.ToLower())  $(Split-Path $_ -Leaf)" } | Set-Content dist\SHA256SUMS.txt -Encoding ascii
Get-Content dist\SHA256SUMS.txt
Write-Host "== done: $($assets.Count) package(s) =="
