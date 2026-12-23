#Requires -Version 7.3
<#
.SYNOPSIS
  Builds the Windows release: bf6-shorts.exe with Python, ffmpeg and Tesseract bundled.

.DESCRIPTION
  1. Creates build/venv with the requirements and PyInstaller.
  2. Bundles run.py and the bf6 package with PyInstaller (one folder, console app).
  3. Copies the committed icons/, assets/, recipes/, styles/ and docs next to the exe.
  4. Adds ffmpeg (pinned Gyan build, SHA-256 checked) to tools/ffmpeg.
  5. Adds Tesseract to tools/tesseract, copied from an installed Tesseract of the pinned
     version. On GitHub Actions the pinned installer (SHA-256 checked) is run silently
     first if needed; locally the build stops and asks you to install it.
  6. Writes _internal/bf6-release.json for `bf6-shorts update`: the version, the SHA-256 of
     each file from step 3 (to tell the user's own edits from files it may update) and the
     program items (every other top-level item, replaced as a whole when updating).
  7. Checks the bundled tools and the exe run, then zips the folder.

  Output: build/dist/bf6-shorts/ and build/bf6-shorts-<Version>-win64.zip.
  Downloads are kept in build/downloads, so rebuilding is quick.

.EXAMPLE
  ./packaging/build.ps1
.EXAMPLE
  ./packaging/build.ps1 -Version v0.1.0 -Python python
#>
param(
    # Goes into the zip's name.
    [string]$Version = "dev",
    # The Python 3.12 to build with. Default: the py launcher's 3.12, else python on PATH.
    [string]$Python = "",
    # An installed Tesseract to copy. Default: look in the usual install folders.
    [string]$TesseractDir = ""
)

$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest is far slower with a progress bar
Set-StrictMode -Version Latest

# Pinned tool versions. To update one, change the URL and put the new file's SHA-256 here.
# The tests use the same: .github/actions/setup (ffmpeg) and workflows/tests.yml (Tesseract).
$Ffmpeg = @{
    Url    = "https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-full_build-shared.zip"
    Sha256 = "d010a19b78d5eae62dca8d4c7f195acd56dae8ed6fb85f72821edd9437da2898"
}
$Tesseract = @{
    Version = "5.4.0.20240606"
    Url     = "https://github.com/UB-Mannheim/tesseract/releases/download/v5.4.0.20240606/tesseract-ocr-w64-setup-5.4.0.20240606.exe"
    Sha256  = "c885fff6998e0608ba4bb8ab51436e1c6775c2bafc2559a19b423e18678b60c9"
}
$PyInstaller = "pyinstaller>=6.22,<7"

$Root = Split-Path $PSScriptRoot -Parent
$Build = Join-Path $Root "build"
$Downloads = Join-Path $Build "downloads"
$Dist = Join-Path $Build "dist"
$App = Join-Path $Dist "bf6-shorts"
$Tools = Join-Path $App "tools"
New-Item -ItemType Directory -Force $Build, $Downloads | Out-Null

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }

function Get-Pinned($spec) {
    $file = Join-Path $Downloads (Split-Path $spec.Url -Leaf)
    if (-not (Test-Path $file) -or (Get-FileHash $file -Algorithm SHA256).Hash -ne $spec.Sha256) {
        Write-Host "Downloading $($spec.Url)"
        Invoke-WebRequest $spec.Url -OutFile $file
    }
    $hash = (Get-FileHash $file -Algorithm SHA256).Hash
    if ($hash -ne $spec.Sha256) {
        Remove-Item $file
        throw "SHA-256 of $(Split-Path $file -Leaf) is $hash, expected $($spec.Sha256)"
    }
    $file
}

function Find-Tesseract {
    $dirs = @($TesseractDir, (Join-Path $env:LOCALAPPDATA "Programs\Tesseract-OCR"),
              (Join-Path $env:ProgramFiles "Tesseract-OCR")) | Where-Object { $_ }
    foreach ($d in $dirs) {
        $exe = Join-Path $d "tesseract.exe"
        if (-not (Test-Path $exe)) { continue }
        $ver = (& $exe --version 2>&1 | Select-Object -First 1) -as [string]
        if ($ver -match [regex]::Escape($Tesseract.Version)) { return $d }
        Write-Host "Skipping $d ($ver): not Tesseract $($Tesseract.Version)"
    }
    $null
}

function Copy-Files($from, $to, [string[]]$names) {
    New-Item -ItemType Directory -Force $to | Out-Null
    foreach ($n in $names) { Copy-Item (Join-Path $from $n) $to -Recurse -Force }
}

# ------------------------------------------------------------------ Python
Step "Python environment"
$venv = Join-Path $Build "venv"
$py = Join-Path $venv "Scripts\python.exe"
if (-not (Test-Path $py)) {
    if ($Python) { & $Python -m venv $venv }
    elseif (Get-Command py -ErrorAction SilentlyContinue) { & py -3.12 -m venv $venv }
    else { & python -m venv $venv }
}
& $py --version
& $py -m pip install --disable-pip-version-check -q -r (Join-Path $Root "requirements.txt") $PyInstaller

# ------------------------------------------------------------------ exe
Step "PyInstaller"
if (Test-Path $App) { Remove-Item $App -Recurse -Force }
& $py -m PyInstaller (Join-Path $Root "run.py") `
    --name bf6-shorts --console --noconfirm --clean --log-level WARN `
    --distpath $Dist --workpath (Join-Path $Build "pyinstaller") --specpath $Build `
    --add-data "$(Join-Path $Root 'bf6\web');bf6\web" `
    --collect-submodules bf6 `
    --exclude-module tkinter

# ------------------------------------------------------------------ data
Step "Project files"
# Only committed files: icons/ also holds weapons you named locally and haven't committed.
$files = & git -C $Root -c core.quotepath=off ls-files -- icons assets recipes styles `
    config.example.yaml README.md LICENSE
# Names that are valid 8.3 names (USG-90~2.png) first, or Windows may give USG-90~11.png the
# alias USG-90~2.PNG and the copy of USG-90~2.png would write over it (see make_zip.py).
$shortFirst = { $n = Split-Path $_ -Leaf; -not ($n -match '~' -and $n -match '^[^.]{1,8}(\.[^.]{0,3})?$') }
foreach ($f in ($files | Sort-Object $shortFirst, { $_.ToLower() })) {
    $dest = Join-Path $App $f
    New-Item -ItemType Directory -Force (Split-Path $dest -Parent) | Out-Null
    Copy-Item (Join-Path $Root $f) $dest
}
Copy-Item (Join-Path $PSScriptRoot "THIRD-PARTY-LICENSES.md") $App
$projectFiles = @($files) + "THIRD-PARTY-LICENSES.md" | Sort-Object
Write-Host "$($files.Count) files"

# ------------------------------------------------------------------ ffmpeg
Step "ffmpeg"
$zip = Get-Pinned $Ffmpeg
$unz = Join-Path $Build "ffmpeg"
if (Test-Path $unz) { Remove-Item $unz -Recurse -Force }
Expand-Archive $zip $unz
$src = (Get-ChildItem $unz -Directory | Select-Object -First 1).FullName
$dst = Join-Path $Tools "ffmpeg"
New-Item -ItemType Directory -Force $dst | Out-Null
Copy-Item (Join-Path $src "bin\ffmpeg.exe"), (Join-Path $src "bin\ffprobe.exe") $dst
Copy-Item (Join-Path $src "bin\*.dll") $dst
Copy-Item (Join-Path $src "LICENSE") (Join-Path $dst "LICENSE.txt")

# ------------------------------------------------------------------ Tesseract
Step "Tesseract"
$tdir = Find-Tesseract
if (-not $tdir) {
    # Installing is fine on a throwaway CI machine, not on someone's own PC (it needs admin
    # and installs system-wide), so locally the build stops and says what to do instead.
    if (-not $env:GITHUB_ACTIONS) {
        throw ("Tesseract $($Tesseract.Version) not found. Install it with " +
               "``winget install UB-Mannheim.TesseractOCR``, or pass -TesseractDir <folder>.")
    }
    $setup = Get-Pinned $Tesseract
    Write-Host "Installing Tesseract $($Tesseract.Version) silently (CI only)"
    $p = Start-Process $setup -ArgumentList "/S" -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "Tesseract installer exited with $($p.ExitCode)" }
    $tdir = Find-Tesseract
    if (-not $tdir) { throw "Tesseract was installed, but tesseract.exe wasn't found in the usual folders" }
}
Write-Host "From $tdir"
$dst = Join-Path $Tools "tesseract"
New-Item -ItemType Directory -Force $dst | Out-Null
Copy-Item (Join-Path $tdir "tesseract.exe") $dst
Copy-Item (Join-Path $tdir "*.dll") $dst
Copy-Item (Join-Path $tdir "doc\LICENSE") (Join-Path $dst "LICENSE.txt")
Copy-Files (Join-Path $tdir "tessdata") (Join-Path $dst "tessdata") eng.traineddata, configs, tessconfigs

# ------------------------------------------------------------------ manifest
Step "Release manifest"
$hashes = [ordered]@{}
foreach ($f in $projectFiles) {
    $hashes[$f] = (Get-FileHash (Join-Path $App $f) -Algorithm SHA256).Hash.ToLower()
}
$projectTop = $projectFiles | ForEach-Object { ($_ -split "/")[0] } | Sort-Object -Unique
$program = @(Get-ChildItem $App -Name | Where-Object { $_ -notin $projectTop } | Sort-Object)
foreach ($need in "bf6-shorts.exe", "_internal", "tools") {
    if ($need -notin $program) { throw "$need is missing from the program items: $($program -join ', ')" }
}
[ordered]@{ version = $Version; program = $program; files = $hashes } | ConvertTo-Json -Depth 3 |
    Set-Content (Join-Path $App "_internal\bf6-release.json") -Encoding utf8NoBOM
Write-Host "program: $($program -join ', '); $($hashes.Count) project files"

# ------------------------------------------------------------------ check
Step "Check"
$env:TESSDATA_PREFIX = $null   # the bundled Tesseract must find its own tessdata
& (Join-Path $Tools "ffmpeg\ffmpeg.exe") -hide_banner -version | Select-Object -First 1
& (Join-Path $Tools "ffmpeg\ffprobe.exe") -hide_banner -version | Select-Object -First 1
$langs = & (Join-Path $Tools "tesseract\tesseract.exe") --list-langs 2>&1 | Out-String
if ($langs -notmatch "(?m)^eng\s*$") { throw "Bundled Tesseract can't find eng.traineddata:`n$langs" }
Write-Host "Tesseract: eng found"
& (Join-Path $App "bf6-shorts.exe") --help | Select-Object -First 1
$reported = & (Join-Path $App "bf6-shorts.exe") --version
if ($reported -ne "bf6-shorts $Version") { throw "bf6-shorts.exe --version says '$reported', expected 'bf6-shorts $Version'" }
Write-Host $reported
foreach ($d in "work", "config.yaml") {   # nothing the checks created may end up in the zip
    if (Test-Path (Join-Path $App $d)) { throw "the checks left $d in the release folder" }
}

# ------------------------------------------------------------------ zip
Step "Zip"
$zipBase = Join-Path $Build "bf6-shorts-$Version-win64"
if (Test-Path "$zipBase.zip") { Remove-Item "$zipBase.zip" }
& $py (Join-Path $PSScriptRoot "make_zip.py") "$zipBase.zip" $Dist "bf6-shorts"   # short names first: see make_zip.py
if ($LASTEXITCODE) { throw "zip failed" }
$mb = [math]::Round((Get-Item "$zipBase.zip").Length / 1MB)
$appMb = [math]::Round((Get-ChildItem $App -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
Write-Host "Done: $zipBase.zip ($mb MB; $appMb MB unzipped)" -ForegroundColor Green
