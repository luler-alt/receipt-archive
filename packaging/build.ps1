<#
.SYNOPSIS
    Baut Belegarchiv als Windows-Programmordner (PyInstaller, onedir) und prüft ihn mit dem Selbsttest.

.DESCRIPTION
    Build script for the packaged application. Runs PyInstaller with
    packaging\belegarchiv.spec. Build output goes to the dev folder only
    (default: ..\..\Belegarchiv-dev\dist and ...\build), never into the
    product folder. Afterwards install.ps1 is copied next to the executables
    (so the dist folder is self-contained for installation), the size is
    reported and the self-test of the built program is run:

        dist\Belegarchiv\belegarchiv-cli.exe --selftest [TESTDATEI]

    Requirements: the dev venv with the product installed (editable) plus
    pyinstaller (see Belegarchiv-dev\README-dev.md).

.PARAMETER DevDir
    Dev folder receiving dist\ and build\ (default: Belegarchiv-dev next to the product folder).
.PARAMETER Python
    Python interpreter with PyInstaller (default: <DevDir>\.venv\Scripts\python.exe).
.PARAMETER TestFile
    Receipt used by the self-test (default: <DevDir>\testdaten\beispielbeleg.jpeg if present).
.PARAMETER SkipSelftest
    Do not run the self-test after building.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File C:\_Daten\Programmierprojekte\Belegarchiv\packaging\build.ps1
#>
[CmdletBinding()]
param(
    [string]$DevDir = "",
    [string]$Python = "",
    [string]$TestFile = "",
    [switch]$SkipSelftest
)

$ErrorActionPreference = "Stop"
# $PSScriptRoot is not available in param() defaults of Windows PowerShell 5.1.
if (-not $DevDir) { $DevDir = Join-Path $PSScriptRoot "..\..\Belegarchiv-dev" }
$DevDir = (Resolve-Path $DevDir).Path
$product = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if (($DevDir.TrimEnd('\') + '\').StartsWith($product.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw "DevDir darf nicht im Produktordner liegen: $DevDir"
}
if (-not $Python) { $Python = Join-Path $DevDir ".venv\Scripts\python.exe" }
if (-not (Test-Path $Python)) { throw "Python nicht gefunden: $Python" }

$dist = Join-Path $DevDir "dist"
$work = Join-Path $DevDir "build"
$spec = Join-Path $PSScriptRoot "belegarchiv.spec"
# No __pycache__ in the product folder (the package is installed editable from there).
$env:PYTHONDONTWRITEBYTECODE = "1"

Write-Host "PyInstaller: $spec -> $dist"
$started = Get-Date
& $Python -m PyInstaller --noconfirm --clean --log-level WARN --distpath $dist --workpath $work $spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller ist fehlgeschlagen (Exit-Code $LASTEXITCODE)." }

$app = Join-Path $dist "Belegarchiv"
Copy-Item (Join-Path $PSScriptRoot "install.ps1") (Join-Path $app "install.ps1") -Force

$bytes = (Get-ChildItem $app -Recurse -File | Measure-Object -Property Length -Sum).Sum
$files = (Get-ChildItem $app -Recurse -File).Count
Write-Host ("Fertig in {0:N0} s: {1} ({2:N1} MB, {3} Dateien)" -f ((Get-Date) - $started).TotalSeconds, $app, ($bytes / 1MB), $files)

if (-not $SkipSelftest) {
    if (-not $TestFile) {
        $candidate = Join-Path $DevDir "testdaten\beispielbeleg.jpeg"
        if (Test-Path $candidate) { $TestFile = $candidate }
    }
    $cli = Join-Path $app "belegarchiv-cli.exe"
    Write-Host "Selbsttest: $cli --selftest $TestFile"
    if ($TestFile) { & $cli --selftest $TestFile } else { & $cli --selftest }
    if ($LASTEXITCODE -ne 0) { throw "Selbsttest fehlgeschlagen (Exit-Code $LASTEXITCODE)." }
}
